// Command agent-state runs the hot paths of the agent-state CLI:
//   - hook <client>: ultra-light emitter that forwards hook stdin + env to the local daemon via Unix socket.
//   - daemon: background consumer (managed by gtd runtime) that normalizes events, updates snapshots/logs,
//     broadcasts macOS DistributedNotifications, and fans out to larkbot notify / cmux enqueue.
//   - snapshot: reads current session snapshots.
//
// install, watch and usage stay in agent_state.py.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	schema       = "agent-pulse.agent.v1"
	notification = "com.agent-pulse.state.v1"
	maxHookBytes = 1 << 20 // 1 MiB safety cap
)

var (
	states = map[string]string{
		"UserPromptSubmit":  "working",
		"PermissionRequest": "approval_requested",
		"PostToolUse":       "working",
		"Stop":              "response_ending",
	}
	antigravityStates = map[string]string{
		"PreInvocation": "working",
		"PostToolUse":   "working",
		"Stop":          "response_ending",
	}
	clients   = map[string]bool{"claude": true, "codex": true, "antigravity": true}
	idPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`)

	// Replaced in tests so they do not invoke external binaries.
	broadcast     = postNotification
	notifySender  = sendLarkbotNotify
	cmuxForwarder = forwardCmuxEnqueue
	projectLookup = resolveProjectViaGTD
)

// hookEnvelope is sent from the short-lived hook emitter to the background daemon.
type hookEnvelope struct {
	Client         string          `json:"client"`
	Payload        json.RawMessage `json:"payload"`
	ReceivedAt     string          `json:"received_at"`
	AgentPID       string          `json:"agent_pid,omitempty"`
	CmuxSurfaceID  string          `json:"cmux_surface_id,omitempty"`
	CmuxSocketPath string          `json:"cmux_socket_path,omitempty"`
	CmuxBin        string          `json:"cmux_bin,omitempty"`
	TermProgram    string          `json:"term_program,omitempty"`
}

// record mirrors the Python dict; field order is the key order consumers see.
type record struct {
	Schema      string `json:"schema"`
	Client      string `json:"client"`
	SessionID   string `json:"session_id"`
	SourceEvent string `json:"source_event"`
	State       string `json:"state"`
	ObservedAt  string `json:"observed_at"`
	TurnID      string `json:"turn_id,omitempty"`
	Project     string `json:"project,omitempty"`
	Since       string `json:"since,omitempty"`
	observed    time.Time
}

func main() {
	os.Exit(run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr))
}

func run(args []string, stdin io.Reader, stdout, stderr io.Writer) (code int) {
	started := time.Now()
	switch {
	case len(args) == 2 && args[0] == "hook" && clients[args[1]]:
		client, jsonResponse := args[1], args[1] == "antigravity"
		defer func() {
			if failure := recover(); failure != nil {
				fmt.Fprintf(stderr, "agent-state: %v\n", failure)
			}
			code = 0 // Observation must not block a client turn.
			if jsonResponse {
				fmt.Fprintln(stdout, "{}") // Codex Stop and all Antigravity hooks expect JSON stdout.
			}
			recordUsage("hook-"+client, started, code)
		}()
		if err := emitHook(client, stdin, &jsonResponse); err != nil {
			fmt.Fprintln(stderr, "agent-state: "+err.Error())
		}
		return 0
	case len(args) == 1 && args[0] == "daemon":
		if err := runDaemon(stderr); err != nil {
			fmt.Fprintln(stderr, "agent-state daemon: "+err.Error())
			return 3
		}
		return 0
	case len(args) == 1 && args[0] == "snapshot":
		defer func() { recordUsage("snapshot", started, code) }()
		out, err := snapshot()
		if err != nil {
			fmt.Fprintln(stderr, "agent-state: "+err.Error())
			return 3
		}
		stdout.Write(out)
		return 0
	case len(args) >= 1 && args[0] == "budget":
		defer func() { recordUsage("budget", started, code) }()
		client := "codex"
		if len(args) == 3 && args[1] == "--client" && clients[args[2]] {
			client = args[2]
		} else if len(args) == 2 && clients[args[1]] {
			client = args[1]
		} else if len(args) != 1 {
			fmt.Fprintln(stderr, "usage: agent-state budget [--client {codex,claude,antigravity}]")
			return 2
		}
		out, err := runBudget(client)
		if err != nil {
			fmt.Fprintln(stderr, "agent-state: "+err.Error())
			return 3
		}
		stdout.Write(out)
		return 0
	default:
		fmt.Fprintln(stderr, "usage: agent-state hook {claude,codex,antigravity} | daemon | snapshot | budget [--client <client>]；install、watch、usage 由 ~/.local/bin/agent-state 提供")
		return 2
	}
}

func stateRoot() string {
	if root, ok := os.LookupEnv("AGENT_PULSE_STATE_DIR"); ok {
		return root
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, "Library/Application Support/agent-pulse/agent-state")
}

func socketPath() string {
	if p, ok := os.LookupEnv("AGENT_STATE_SOCKET"); ok && p != "" {
		return p
	}
	return filepath.Join(stateRoot(), "daemon.sock")
}

func emitHook(client string, stdin io.Reader, jsonResponse *bool) error {
	data, err := io.ReadAll(io.LimitReader(stdin, maxHookBytes))
	if err != nil {
		return err
	}
	trimmed := bytes.TrimSpace(data)
	if len(trimmed) == 0 || trimmed[0] != '{' || !json.Valid(trimmed) {
		return errors.New("hook 输入不是 JSON 对象")
	}
	if client == "codex" {
		var peek struct {
			Event string `json:"hook_event_name"`
		}
		if json.Unmarshal(trimmed, &peek) == nil && peek.Event == "Stop" {
			*jsonResponse = true
		}
	}
	agentPID := os.Getenv("CMUX_CODEX_PID")
	if agentPID == "" {
		agentPID = strconv.Itoa(os.Getppid())
	}
	env := hookEnvelope{
		Client:         client,
		Payload:        json.RawMessage(trimmed),
		ReceivedAt:     time.Now().UTC().Format("2006-01-02T15:04:05.000000+00:00"),
		AgentPID:       agentPID,
		CmuxSurfaceID:  os.Getenv("CMUX_SURFACE_ID"),
		CmuxSocketPath: os.Getenv("CMUX_SOCKET_PATH"),
		CmuxBin:        firstNonEmpty(os.Getenv("CMUX_CODEX_HOOK_CMUX_BIN"), os.Getenv("CMUX_BUNDLED_CLI_PATH")),
		TermProgram:    os.Getenv("TERM_PROGRAM"),
	}
	if os.Getenv("AGENT_STATE_INLINE") == "1" {
		return processEnvelope(&env, defaultProjectCache)
	}
	return sendToDaemon(&env)
}

func firstNonEmpty(vals ...string) string {
	for _, v := range vals {
		if v != "" {
			return v
		}
	}
	return ""
}

func sendToDaemon(env *hookEnvelope) error {
	wire, err := json.Marshal(env)
	if err != nil {
		return err
	}
	wire = append(wire, '\n')
	conn, err := net.DialTimeout("unix", socketPath(), 50*time.Millisecond)
	if err != nil {
		return fmt.Errorf("daemon 未连接 (%s): %w", socketPath(), err)
	}
	defer conn.Close()
	_ = conn.SetWriteDeadline(time.Now().Add(100 * time.Millisecond))
	_, err = conn.Write(wire)
	return err
}

func isFirstInvocation(payload map[string]any) bool {
	raw, present := payload["invocationNum"]
	if !present || raw == nil {
		return true
	}
	num, ok := raw.(float64)
	return ok && num == 0
}

func antigravityCwd(payload map[string]any) any {
	if cwd, ok := payload["cwd"].(string); ok && cwd != "" {
		return cwd
	}
	if paths, ok := payload["workspacePaths"].([]any); ok && len(paths) > 0 {
		return paths[0]
	}
	return nil
}

func normalize(client string, payload map[string]any, now time.Time) (*record, error) {
	var event, state, session string
	var ok bool
	if client == "antigravity" {
		event, _ = payload["hookEventName"].(string)
		state, ok = antigravityStates[event]
		if !ok {
			return nil, nil
		}
		session, _ = payload["conversationId"].(string)
	} else {
		event, _ = payload["hook_event_name"].(string)
		state, ok = states[event]
		if !ok {
			return nil, nil
		}
		if path, present := payload["transcript_path"]; present && path == nil {
			return nil, nil // Codex internal threads keep no rollout and are shut down without Stop.
		}
		session, _ = payload["session_id"].(string)
	}
	if !idPattern.MatchString(session) {
		return nil, errors.New("hook session_id 缺失或格式未知")
	}
	r := &record{
		Schema:      schema,
		Client:      client,
		SessionID:   session,
		SourceEvent: event,
		State:       state,
		ObservedAt:  now.UTC().Format("2006-01-02T15:04:05.000000+00:00"),
		observed:    now,
	}
	if client != "antigravity" {
		if turn, ok := payload["turn_id"].(string); ok && idPattern.MatchString(turn) {
			r.TurnID = turn
		}
	}
	return r, nil
}

type cachedProject struct {
	label     string
	expiresAt time.Time
}

type projectCache struct {
	mu      sync.Mutex
	entries map[string]cachedProject
	ttl     time.Duration
}

var defaultProjectCache = &projectCache{
	entries: make(map[string]cachedProject),
	ttl:     10 * time.Minute,
}

func (c *projectCache) resolve(raw any) string {
	cwd, ok := raw.(string)
	if !ok || !strings.HasPrefix(cwd, "/") {
		return ""
	}
	if c != nil {
		c.mu.Lock()
		if entry, found := c.entries[cwd]; found && time.Now().Before(entry.expiresAt) {
			c.mu.Unlock()
			return entry.label
		}
		c.mu.Unlock()
	}
	label := projectLookup(cwd)
	if c != nil && label != "" {
		c.mu.Lock()
		c.entries[cwd] = cachedProject{label: label, expiresAt: time.Now().Add(c.ttl)}
		c.mu.Unlock()
	}
	return label
}

func resolveProjectViaGTD(cwd string) string {
	if home, err := os.UserHomeDir(); err == nil {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, filepath.Join(home, ".ai/scripts/gtd"), "projects", "resolve", "--cwd", cwd)
		cmd.WaitDelay = 200 * time.Millisecond
		out, _ := cmd.Output()
		var doc struct {
			Projects []struct {
				Abbr any `json:"abbr"`
			} `json:"projects"`
		}
		if json.Unmarshal(out, &doc) == nil && len(doc.Projects) > 0 {
			if abbr, ok := doc.Projects[0].Abbr.(string); ok && abbr != "" {
				return truncate(abbr, 64)
			}
		}
	}
	name := ""
	for _, part := range strings.Split(cwd, "/") {
		if part != "" && part != "." {
			name = part
		}
	}
	return truncate(name, 64)
}

func truncate(s string, limit int) string {
	if runes := []rune(s); len(runes) > limit {
		return string(runes[:limit])
	}
	return s
}

func publish(r *record) error {
	sum := sha256.Sum256([]byte(r.Client + "\x00" + r.SessionID))
	key := hex.EncodeToString(sum[:])
	dir := filepath.Join(stateRoot(), "sessions")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	lock, err := os.OpenFile(filepath.Join(dir, key+".lock"), os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o666)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX); err != nil {
		return err
	}
	path := filepath.Join(dir, key+".json")
	previous := map[string]any{}
	if data, err := os.ReadFile(path); err == nil {
		if err := json.Unmarshal(data, &previous); err != nil {
			return err
		}
	} else if !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	if r.Project == "" {
		if project, ok := previous["project"].(string); ok && project != "" {
			r.Project = project
		}
	}
	since, _ := previous["since"].(string)
	if since != "" && same(previous, "state", r.State) && same(previous, "turn_id", r.TurnID) {
		r.Since = since
	} else {
		r.Since = r.ObservedAt
	}
	if err := writeAtomic(path, r); err != nil {
		return err
	}
	if len(previous) > 0 && same(previous, "state", r.State) && same(previous, "turn_id", r.TurnID) &&
		same(previous, "project", r.Project) && same(previous, "since", r.Since) {
		return nil
	}
	if err := appendEvent(r); err != nil {
		return err
	}
	return broadcast(r)
}

func same(previous map[string]any, field, value string) bool {
	stored, present := previous[field]
	if value == "" {
		return !present || stored == nil
	}
	text, ok := stored.(string)
	return ok && text == value
}

func writeAtomic(path string, r *record) error {
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(r); err != nil {
		return err
	}
	stream, err := os.CreateTemp(filepath.Dir(path), "tmp")
	if err != nil {
		return err
	}
	if _, err := stream.Write(buf.Bytes()); err != nil {
		stream.Close()
		os.Remove(stream.Name())
		return err
	}
	if err := stream.Close(); err != nil {
		os.Remove(stream.Name())
		return err
	}
	return os.Rename(stream.Name(), path)
}

func line(r *record) string {
	pairs := [][2]string{{"schema", r.Schema}, {"client", r.Client}, {"session_id", r.SessionID},
		{"source_event", r.SourceEvent}, {"state", r.State}, {"observed_at", r.ObservedAt},
		{"turn_id", r.TurnID}, {"project", r.Project}, {"since", r.Since}}
	parts := make([]string, 0, len(pairs))
	for i, pair := range pairs {
		if pair[1] == "" && i >= 6 {
			continue
		}
		parts = append(parts, jsonString(pair[0])+": "+jsonString(pair[1]))
	}
	return "{" + strings.Join(parts, ", ") + "}"
}

func jsonString(s string) string {
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	encoder.Encode(s)
	return strings.TrimSuffix(buf.String(), "\n")
}

func appendEvent(r *record) error {
	dir := filepath.Join(stateRoot(), "events")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	path := filepath.Join(dir, r.observed.Local().Format("2006-01-02")+".jsonl")
	stream, err := os.OpenFile(path, os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o666)
	if err != nil {
		return err
	}
	_, err = stream.WriteString(line(r) + "\n")
	if closeErr := stream.Close(); err == nil {
		err = closeErr
	}
	return err
}

func postNotification(r *record) error {
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	if executable, err = filepath.EvalSymlinks(executable); err != nil {
		return err
	}
	name := notification
	if value, ok := os.LookupEnv("AGENT_PULSE_NOTIFICATION"); ok {
		name = value
	}
	transport := filepath.Join(filepath.Dir(filepath.Dir(executable)), "agent_state_transport.js")
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/osascript", "-l", "JavaScript", transport, "post", name)
	cmd.WaitDelay = 200 * time.Millisecond
	cmd.Stdin = strings.NewReader(line(r))
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("macOS 广播超时：%w", ctx.Err())
		}
		return errors.New("macOS 广播失败：" + truncate(strings.TrimSpace(stderr.String()), 400))
	}
	return nil
}

func snapshot() ([]byte, error) {
	paths, err := filepath.Glob(filepath.Join(stateRoot(), "sessions", "*.json"))
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	buf.WriteString(`{"schema":` + jsonString(schema) + `,"command":"snapshot","result":[`)
	for i, path := range paths {
		data, err := os.ReadFile(path)
		if err != nil {
			return nil, err
		}
		if !json.Valid(data) {
			return nil, fmt.Errorf("快照不是合法 JSON：%s", path)
		}
		if i > 0 {
			buf.WriteByte(',')
		}
		buf.Write(bytes.TrimSpace(data))
	}
	buf.WriteString("]}")
	var out bytes.Buffer
	if err := json.Indent(&out, buf.Bytes(), "", "  "); err != nil {
		return nil, err
	}
	out.WriteByte('\n')
	return out.Bytes(), nil
}

func recordUsage(command string, started time.Time, code int) {
	dir, ok := os.LookupEnv("AI_META_USAGE_DIR")
	home, _ := os.UserHomeDir()
	if !ok {
		dir = filepath.Join(home, ".ai", "usage")
	} else if dir == "~" || strings.HasPrefix(dir, "~/") {
		dir = home + dir[1:]
	}
	if os.MkdirAll(dir, 0o777) != nil {
		return
	}
	stream, err := os.OpenFile(filepath.Join(dir, "agent-state.jsonl"), os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o666)
	if err != nil {
		return
	}
	defer stream.Close()
	duration := int64(math.RoundToEven(float64(time.Since(started).Microseconds()) / 1000))
	fmt.Fprintf(stream, "{\"command\": %s, \"time\": %s, \"duration_ms\": %d, \"exit_code\": %d, \"source\": \"unknown\"}\n",
		jsonString(command), jsonString(time.Now().Format("2006-01-02T15:04:05-07:00")), duration, code)
}
