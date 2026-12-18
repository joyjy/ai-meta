package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"sync"
	"syscall"
	"time"
)

var (
	cmuxCodexEvents = map[string]string{
		"SessionStart":     "session-start",
		"UserPromptSubmit": "prompt-submit",
		"PostToolUse":      "post-tool-use",
		"Stop":             "stop",
	}
	cmuxAntigravityEvents = map[string]string{
		"SessionStart":  "session-start",
		"SessionEnd":    "session-end",
		"PreInvocation": "prompt-submit",
		"Stop":          "stop",
		"Notification":  "notification",
	}
)

func runDaemon(stderr io.Writer) error {
	sock := socketPath()
	if err := os.MkdirAll(filepath.Dir(sock), 0o700); err != nil {
		return err
	}
	_ = os.Remove(sock)
	ln, err := net.Listen("unix", sock)
	if err != nil {
		return err
	}
	_ = os.Chmod(sock, 0o600)
	defer func() {
		ln.Close()
		_ = os.Remove(sock)
	}()

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()

	return serveDaemon(ctx, ln, stderr)
}

func serveDaemon(ctx context.Context, ln net.Listener, stderr io.Writer) error {
	queue := make(chan *hookEnvelope, 512)
	cache := &projectCache{
		entries: make(map[string]cachedProject),
		ttl:     10 * time.Minute,
	}

	// Refresh Codex quota on startup and every 5 minutes as a lightweight fallback,
	// and verify ~/.ai/instructions.md remains a symlink.
	go func() {
		checkInstructionsSymlink(stderr)
		refreshCodexQuota("", true)
		ticker := time.NewTicker(5 * time.Minute)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				refreshCodexQuota("", false)
			}
		}
	}()

	var workerWG sync.WaitGroup
	workerWG.Add(1)
	go func() {
		defer workerWG.Done()
		for env := range queue {
			if err := processEnvelope(env, cache); err != nil {
				fmt.Fprintf(stderr, "agent-state daemon: %v\n", err)
			}
		}
	}()

	go func() {
		<-ctx.Done()
		ln.Close()
	}()

	var connWG sync.WaitGroup
	for {
		conn, err := ln.Accept()
		if err != nil {
			if ctx.Err() != nil || errors.Is(err, net.ErrClosed) {
				break
			}
			fmt.Fprintf(stderr, "agent-state daemon accept: %v\n", err)
			continue
		}
		connWG.Add(1)
		go func(c net.Conn) {
			defer connWG.Done()
			handleConn(c, queue, stderr)
		}(conn)
	}

	connWG.Wait()
	close(queue)
	workerWG.Wait()
	return nil
}

func handleConn(conn net.Conn, queue chan<- *hookEnvelope, stderr io.Writer) {
	defer conn.Close()
	_ = conn.SetReadDeadline(time.Now().Add(200 * time.Millisecond))
	reader := bufio.NewReaderSize(conn, 64*1024)
	raw, err := reader.ReadBytes('\n')
	if err != nil && !errors.Is(err, io.EOF) {
		fmt.Fprintf(stderr, "agent-state daemon read: %v\n", err)
		return
	}
	raw = bytes.TrimSpace(raw)
	if len(raw) == 0 {
		return
	}
	var env hookEnvelope
	if err := json.Unmarshal(raw, &env); err != nil {
		fmt.Fprintf(stderr, "agent-state daemon decode: %v\n", err)
		return
	}
	select {
	case queue <- &env:
	default:
		fmt.Fprintf(stderr, "agent-state daemon: queue full, dropping %s event\n", env.Client)
	}
}

func processEnvelope(env *hookEnvelope, cache *projectCache) error {
	var payload map[string]any
	if err := json.Unmarshal(env.Payload, &payload); err != nil || payload == nil {
		return errors.New("hook 输入不是 JSON 对象")
	}

	observed := time.Now()
	if env.ReceivedAt != "" {
		if parsed, err := time.Parse("2006-01-02T15:04:05.000000+00:00", env.ReceivedAt); err == nil {
			observed = parsed
		}
	}

	var firstErr error
	recordErr := func(err error) {
		if err != nil && firstErr == nil {
			firstErr = err
		}
	}

	// 1. State snapshot + event log + macOS DistributedNotification broadcast.
	r, err := normalize(env.Client, payload, observed)
	recordErr(err)
	if r != nil {
		if r.SourceEvent == "UserPromptSubmit" {
			r.Project = cache.resolve(payload["cwd"])
		} else if env.Client == "antigravity" && r.SourceEvent == "PreInvocation" && isFirstInvocation(payload) {
			r.Project = cache.resolve(antigravityCwd(payload))
		}
		recordErr(publish(r))
	}

	// 2. Claude Notification -> larkbot notify (replaces synchronous claude-notify hook).
	if env.Client == "claude" && os.Getenv("AGENT_STATE_NOTIFY_FORWARD") != "0" {
		if event, _ := payload["hook_event_name"].(string); event == "Notification" {
			recordErr(handleClaudeNotification(env, payload))
		}
	}

	// 3. cmux A-class enqueue forwarding (non-blocking UI state; never touches PermissionRequest feed).
	if env.CmuxSurfaceID != "" && os.Getenv("AGENT_STATE_CMUX_FORWARD") != "0" {
		if agent, cmuxEvent, ok := mapCmuxEnqueue(env.Client, payload); ok {
			recordErr(cmuxForwarder(env, agent, cmuxEvent))
		}
	}

	// 4. Refresh Codex quota directly from Stop hook's transcript_path (zero directory scan).
	if env.Client == "codex" {
		if event, _ := payload["hook_event_name"].(string); event == "Stop" {
			if tp, ok := payload["transcript_path"].(string); ok && tp != "" {
				go refreshCodexQuota(tp, false)
			}
		}
	}

	return firstErr
}

func handleClaudeNotification(env *hookEnvelope, payload map[string]any) error {
	ntype, _ := payload["notification_type"].(string)
	var presentation string
	switch ntype {
	case "idle_prompt":
		presentation = "glance"
	case "permission_prompt":
		presentation = "focus"
	default:
		return nil
	}
	message, _ := payload["message"].(string)
	if message == "" {
		message, _ = payload["title"].(string)
	}
	if message == "" {
		return nil
	}
	cwd, _ := payload["cwd"].(string)
	title := "Claude - " + filepath.Base(cwd)
	if cwd == "" {
		title = "Claude"
	}
	return notifySender(presentation, title, message, env.TermProgram)
}

func sendLarkbotNotify(presentation, title, message, termProgram string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	larkbot := filepath.Join(home, "Documents/me/Projects/larkbot/larkbot")
	if _, err := os.Stat(larkbot); err != nil {
		return nil
	}
	args := []string{"notify", "send", "--presentation", presentation}
	if termProgram == "iTerm.app" {
		args = append(args, "--click", "file:///Applications/iTerm.app")
	}
	args = append(args, "--title", title, message)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, larkbot, args...)
	cmd.WaitDelay = 200 * time.Millisecond
	_ = cmd.Run()
	return nil
}

func mapCmuxEnqueue(client string, payload map[string]any) (string, string, bool) {
	switch client {
	case "codex":
		ev, _ := payload["hook_event_name"].(string)
		if mapped, ok := cmuxCodexEvents[ev]; ok {
			return "codex", mapped, true
		}
	case "antigravity":
		ev, _ := payload["hookEventName"].(string)
		if mapped, ok := cmuxAntigravityEvents[ev]; ok {
			return "antigravity", mapped, true
		}
	}
	return "", "", false
}

func resolveCmuxBinary(preferred string) string {
	candidates := []string{preferred, "/Applications/cmux.app/Contents/Resources/bin/cmux"}
	for _, c := range candidates {
		if c == "" {
			continue
		}
		if info, err := os.Stat(c); err == nil && !info.IsDir() && info.Mode()&0o111 != 0 {
			return c
		}
	}
	if found, err := exec.LookPath("cmux"); err == nil {
		return found
	}
	return ""
}

func forwardCmuxEnqueue(env *hookEnvelope, agent, cmuxEvent string) error {
	bin := resolveCmuxBinary(env.CmuxBin)
	if bin == "" {
		return nil
	}
	sock := env.CmuxSocketPath
	if sock == "" {
		if home, err := os.UserHomeDir(); err == nil {
			sock = filepath.Join(home, ".local/state/cmux/cmux.sock")
		}
	}
	args := []string{}
	if sock != "" {
		args = append(args, "--socket", sock)
	}
	args = append(args, "hooks", "enqueue", agent, cmuxEvent)

	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, bin, args...)
	cmd.WaitDelay = 200 * time.Millisecond
	cmd.Stdin = bytes.NewReader(env.Payload)
	cmdEnv := append(os.Environ(),
		"CMUX_SURFACE_ID="+env.CmuxSurfaceID,
		"CMUXTERM_CLI_RESPONSE_TIMEOUT_SEC=0.5",
	)
	if sock != "" {
		cmdEnv = append(cmdEnv, "CMUX_SOCKET_PATH="+sock)
	}
	if agent == "codex" && env.AgentPID != "" {
		cmdEnv = append(cmdEnv, "CMUX_CODEX_PID="+env.AgentPID)
	}
	cmd.Env = cmdEnv
	_ = cmd.Run()
	return nil
}

func checkInstructionsSymlink(stderr io.Writer) {
	home, err := os.UserHomeDir()
	if err != nil {
		return
	}
	target := filepath.Join(home, ".ai", "instructions.md")
	info, err := os.Lstat(target)
	if err != nil {
		return
	}
	if info.Mode()&os.ModeSymlink == 0 {
		msg := "~/.ai/instructions.md 已被替换为真实文件（非软链），请回 ai-meta checkout 运行 bash install.sh 修复"
		fmt.Fprintf(stderr, "agent-state daemon: %s\n", msg)
		if os.Getenv("AGENT_STATE_NOTIFY_FORWARD") != "0" {
			_ = notifySender("glance", "ai-meta 软链异常", msg, "")
		}
	}
}
