package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func setupTestEnv(t *testing.T) (string, string) {
	t.Helper()
	root := t.TempDir()
	sockDir, err := os.MkdirTemp("/tmp", "as-*")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(sockDir) })
	sock := filepath.Join(sockDir, "d.sock")
	t.Setenv("AGENT_PULSE_STATE_DIR", filepath.Join(root, "state"))
	t.Setenv("AI_META_USAGE_DIR", filepath.Join(root, "usage"))
	t.Setenv("AGENT_STATE_SOCKET", sock)
	return root, sock
}

func hookRun(t *testing.T, client, payload string) string {
	t.Helper()
	var stdout, stderr bytes.Buffer
	if code := run([]string{"hook", client}, strings.NewReader(payload), &stdout, &stderr); code != 0 {
		t.Fatalf("hook exit %d: %s", code, stderr.String())
	}
	if stderr.Len() > 0 {
		t.Logf("hook %s stderr: %s", client, stderr.String())
	}
	return stdout.String()
}

func TestDaemonEndToEndAndFanout(t *testing.T) {
	_, sock := setupTestEnv(t)

	var (
		mu         sync.Mutex
		broadcasts []*record
		notifies   []string
		cmuxCalls  []string
	)
	origBroadcast, origNotify, origCmux, origLookup := broadcast, notifySender, cmuxForwarder, projectLookup
	broadcast = func(r *record) error {
		mu.Lock()
		broadcasts = append(broadcasts, r)
		mu.Unlock()
		return nil
	}
	notifySender = func(presentation, title, message, termProgram string) error {
		mu.Lock()
		notifies = append(notifies, presentation+"|"+title+"|"+message)
		mu.Unlock()
		return nil
	}
	cmuxForwarder = func(env *hookEnvelope, agent, cmuxEvent string) error {
		mu.Lock()
		cmuxCalls = append(cmuxCalls, agent+":"+cmuxEvent+":"+env.CmuxSurfaceID)
		mu.Unlock()
		return nil
	}
	projectLookup = func(cwd string) string { return "amt" }
	t.Cleanup(func() {
		broadcast, notifySender, cmuxForwarder, projectLookup = origBroadcast, origNotify, origCmux, origLookup
	})

	ln, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	var daemonErr bytes.Buffer
	go func() {
		defer close(done)
		_ = serveDaemon(ctx, ln, &daemonErr)
	}()

	// 1. Claude lifecycle + Notification
	hookRun(t, "claude", `{"hook_event_name":"UserPromptSubmit","session_id":"c1","cwd":"/work/ai-meta"}`)
	hookRun(t, "claude", `{"hook_event_name":"PostToolUse","session_id":"c1"}`)
	hookRun(t, "claude", `{"hook_event_name":"Notification","notification_type":"permission_prompt","cwd":"/work/ai-meta","message":"allow?"}`)
	hookRun(t, "claude", `{"hook_event_name":"Stop","session_id":"c1"}`)

	// 2. Codex with cmux surface: Stop returns "{}", PermissionRequest must NOT forward to cmux enqueue
	t.Setenv("CMUX_SURFACE_ID", "surface:42")
	hookRun(t, "codex", `{"hook_event_name":"PermissionRequest","session_id":"x1"}`)
	if out := hookRun(t, "codex", `{"hook_event_name":"Stop","session_id":"x1","transcript_path":null}`); out != "{}\n" {
		t.Fatalf("codex Stop stdout = %q, want {}", out)
	}
	if out := hookRun(t, "codex", `{"hook_event_name":"Stop","session_id":"x1"}`); out != "{}\n" {
		t.Fatalf("codex Stop stdout = %q, want {}", out)
	}

	// 3. Antigravity always returns "{}" and forwards cmux enqueue
	if out := hookRun(t, "antigravity", `{"hookEventName":"PreInvocation","conversationId":"agy-1","invocationNum":0,"cwd":"/work/ai-meta"}`); out != "{}\n" {
		t.Fatalf("antigravity stdout = %q, want {}", out)
	}

	// Wait for daemon worker to process all async events before shutting down.
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		mu.Lock()
		ready := len(broadcasts) == 5 && len(notifies) == 1 && len(cmuxCalls) == 3
		mu.Unlock()
		if ready {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	cancel()
	<-done

	mu.Lock()
	defer mu.Unlock()
	// Broadcasts: c1 UserPromptSubmit (working), c1 Stop (response_ending) [PostToolUse deduped],
	// x1 PermissionRequest, x1 Stop, agy-1 PreInvocation = 5
	if len(broadcasts) != 5 {
		t.Fatalf("broadcasts = %d, want 5", len(broadcasts))
	}
	if broadcasts[0].Project != "amt" {
		t.Fatalf("project = %q, want amt", broadcasts[0].Project)
	}
	if len(notifies) != 1 || notifies[0] != "focus|Claude - ai-meta|allow?" {
		t.Fatalf("notifies = %v", notifies)
	}
	// cmux calls: codex:stop (x2, including transcript_path null which still forwards stop to cmux), agy:prompt-submit.
	// PermissionRequest must NOT be forwarded.
	for _, c := range cmuxCalls {
		if strings.Contains(c, "permission") {
			t.Fatalf("unexpected cmux forward for permission: %s", c)
		}
	}
	if len(cmuxCalls) != 3 {
		t.Fatalf("cmuxCalls = %v, want 3", cmuxCalls)
	}

	// Snapshot readable
	var out, errBuf bytes.Buffer
	if code := run([]string{"snapshot"}, strings.NewReader(""), &out, &errBuf); code != 0 {
		t.Fatalf("snapshot exit %d: %s", code, errBuf.String())
	}
	var snap struct {
		Result []map[string]any `json:"result"`
	}
	if err := json.Unmarshal(out.Bytes(), &snap); err != nil || len(snap.Result) != 3 {
		t.Fatalf("snapshot invalid: %s", out.String())
	}
}

func TestHookNonBlockingWhenDaemonDown(t *testing.T) {
	setupTestEnv(t)
	start := time.Now()
	if out := hookRun(t, "antigravity", `{"hookEventName":"Stop","conversationId":"agy-down"}`); out != "{}\n" {
		t.Fatalf("stdout = %q, want {}", out)
	}
	if elapsed := time.Since(start); elapsed > 500*time.Millisecond {
		t.Fatalf("hook took too long without daemon: %v", elapsed)
	}
}

func TestRemainingWorkdaysAndBudgetEvaluation(t *testing.T) {
	loc := time.FixedZone("CST", 8*3600)
	// Friday 12:00 -> next Tuesday 12:00: 0.5 (Fri) + 0 (Sat) + 0 (Sun) + 1.0 (Mon) + 0.5 (Tue) = 2.0 workdays.
	now := time.Date(2026, 12, 18, 12, 0, 0, 0, loc) // 2026-12-18 is Friday
	reset := time.Date(2026, 12, 22, 12, 0, 0, 0, loc)
	wd := remainingWorkdays(now, reset)
	if wd < 1.99 || wd > 2.01 {
		t.Fatalf("remainingWorkdays = %v, want 2.0", wd)
	}

	// 2.0 workdays left, 7d used 74% -> 26% remaining -> 13%/workday (< 15%) -> reserve
	qReserve := &clientQuota{
		Client:    "codex",
		UpdatedAt: now.Unix(),
		FiveHour:  &quotaWindow{UsedPercent: 20, ResetsAt: now.Add(2 * time.Hour).Unix(), WindowMinutes: fiveHourMinutes},
		SevenDay:  &quotaWindow{UsedPercent: 74, ResetsAt: reset.Unix(), WindowMinutes: weekMinutes},
	}
	rep := evaluateBudget("codex", qReserve, 1, now)
	if rep.Decision != "reserve" {
		t.Fatalf("decision = %s, want reserve (%s)", rep.Decision, rep.Summary)
	}

	// 2.0 workdays left, 7d used 60% -> 40% remaining -> 20%/workday (>= 15%) -> allow
	qAllow := &clientQuota{
		Client:    "codex",
		UpdatedAt: now.Unix(),
		FiveHour:  &quotaWindow{UsedPercent: 30, ResetsAt: now.Add(2 * time.Hour).Unix(), WindowMinutes: fiveHourMinutes},
		SevenDay:  &quotaWindow{UsedPercent: 60, ResetsAt: reset.Unix(), WindowMinutes: weekMinutes},
	}
	rep = evaluateBudget("codex", qAllow, 0, now)
	if rep.Decision != "allow" {
		t.Fatalf("decision = %s, want allow (%s)", rep.Decision, rep.Summary)
	}

	// 5h used 90% -> 10% remaining (< 15%) -> reserve even when 7d is plenty
	qFiveHour := &clientQuota{
		Client:    "codex",
		UpdatedAt: now.Unix(),
		FiveHour:  &quotaWindow{UsedPercent: 90, ResetsAt: now.Add(2 * time.Hour).Unix(), WindowMinutes: fiveHourMinutes},
		SevenDay:  &quotaWindow{UsedPercent: 20, ResetsAt: reset.Unix(), WindowMinutes: weekMinutes},
	}
	rep = evaluateBudget("codex", qFiveHour, 0, now)
	if rep.Decision != "reserve" {
		t.Fatalf("decision = %s, want reserve (%s)", rep.Decision, rep.Summary)
	}
}
