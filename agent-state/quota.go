package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	budgetSchema       = "agent-state.budget.v1"
	quotaTailBytes     = 512 * 1024
	fiveHourMinutes    = 5 * 60
	weekMinutes        = 7 * 24 * 60
	defaultMinWorkday  = 15.0
	defaultMinFiveHour = 15.0
	quotaStaleSeconds  = 24 * 3600
	codexRefreshMinGap = 30 * time.Second
)

type quotaWindow struct {
	UsedPercent   float64 `json:"used_percent"`
	ResetsAt      int64   `json:"resets_at,omitempty"`
	WindowMinutes int     `json:"window_minutes,omitempty"`
}

type clientQuota struct {
	Client    string       `json:"client"`
	FiveHour  *quotaWindow `json:"five_hour,omitempty"`
	SevenDay  *quotaWindow `json:"seven_day,omitempty"`
	UpdatedAt int64        `json:"updated_at"`
	Source    string       `json:"source,omitempty"`
}

type quotaStore struct {
	Clients map[string]*clientQuota `json:"clients"`
}

type budgetReport struct {
	Schema              string       `json:"schema"`
	Client              string       `json:"client"`
	Decision            string       `json:"decision"` // "allow" | "reserve" | "unknown"
	Summary             string       `json:"summary"`
	ThresholdPerWorkday float64      `json:"threshold_per_workday"`
	RemainingWorkdays   *float64     `json:"remaining_workdays,omitempty"`
	PerWorkdayPercent   *float64     `json:"per_workday_percent,omitempty"`
	FiveHour            *quotaWindow `json:"five_hour,omitempty"`
	SevenDay            *quotaWindow `json:"seven_day,omitempty"`
	ActiveSessions      int          `json:"active_sessions"`
	UpdatedAt           int64        `json:"updated_at,omitempty"`
	Stale               bool         `json:"stale"`
}

var (
	quotaMu          sync.Mutex
	lastCodexRefresh time.Time
)

func quotaFilePath() string {
	return filepath.Join(stateRoot(), "quota.json")
}

func beaconQuotaDir() string {
	if dir, ok := os.LookupEnv("AGENT_PULSE_BEACON_DIR"); ok && dir != "" {
		return dir
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, "Library/Application Support/agent-pulse/beacon")
}

func codexSessionsRoot() string {
	if dir, ok := os.LookupEnv("CODEX_SESSIONS_DIR"); ok && dir != "" {
		return dir
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".codex/sessions")
}

// remainingWorkdays returns the fractional number of Mon-Fri days in [now, reset] using local time.
func remainingWorkdays(now, reset time.Time) float64 {
	if !reset.After(now) {
		return 0
	}
	loc := now.Location()
	cur := now.In(loc)
	end := reset.In(loc)
	total := 0.0
	for cur.Before(end) {
		nextDay := time.Date(cur.Year(), cur.Month(), cur.Day()+1, 0, 0, 0, 0, loc)
		segEnd := end
		if nextDay.Before(segEnd) {
			segEnd = nextDay
		}
		wd := cur.Weekday()
		if wd != time.Saturday && wd != time.Sunday {
			total += segEnd.Sub(cur).Seconds() / 86400.0
		}
		cur = segEnd
	}
	return total
}

func minWorkdayThreshold() float64 {
	if raw, ok := os.LookupEnv("AGENT_STATE_WORKDAY_MIN_PERCENT"); ok && raw != "" {
		if v, err := strconv.ParseFloat(raw, 64); err == nil && v > 0 && v <= 100 {
			return v
		}
	}
	return defaultMinWorkday
}

func round1(v float64) float64 {
	return math.Round(v*10) / 10
}

func evaluateBudget(client string, q *clientQuota, activeSessions int, now time.Time) budgetReport {
	threshold := minWorkdayThreshold()
	rep := budgetReport{
		Schema:              budgetSchema,
		Client:              client,
		Decision:            "unknown",
		ThresholdPerWorkday: threshold,
		ActiveSessions:      activeSessions,
	}
	if q == nil || (q.SevenDay == nil && q.FiveHour == nil) {
		rep.Stale = true
		rep.Summary = fmt.Sprintf("%s 额度未知（无可用缓存），保守处理不主动派活", client)
		return rep
	}
	rep.FiveHour = q.FiveHour
	rep.SevenDay = q.SevenDay
	rep.UpdatedAt = q.UpdatedAt
	if q.UpdatedAt == 0 || now.Unix()-q.UpdatedAt > quotaStaleSeconds {
		rep.Stale = true
		rep.Summary = fmt.Sprintf("%s 额度缓存已过期（超过 24 小时），保守处理不主动派活", client)
		return rep
	}

	// Short-term 5h protection: avoid hitting immediate rate limit when < 15% left.
	if q.FiveHour != nil && (q.FiveHour.ResetsAt == 0 || q.FiveHour.ResetsAt > now.Unix()) {
		rem5 := math.Max(0, 100-q.FiveHour.UsedPercent)
		if rem5 < defaultMinFiveHour {
			rep.Decision = "reserve"
			rep.Summary = fmt.Sprintf("%s 5h 额度仅剩 %.0f%%（<%.0f%%），先留给自己用", client, rem5, defaultMinFiveHour)
			return rep
		}
	}

	if q.SevenDay == nil {
		rep.Decision = "allow"
		rep.Summary = fmt.Sprintf("%s 暂无 7d 限制数据且 5h 充裕，可以派活", client)
		return rep
	}

	rem7 := math.Max(0, 100-q.SevenDay.UsedPercent)
	var wd float64
	if q.SevenDay.ResetsAt > 0 {
		wd = remainingWorkdays(now, time.Unix(q.SevenDay.ResetsAt, 0).In(now.Location()))
	} else {
		wd = 1.0
	}
	effectiveWD := wd
	if effectiveWD < 1.0 {
		effectiveWD = 1.0
	}
	perWD := rem7 / effectiveWD
	wdRounded := round1(wd)
	perRounded := round1(perWD)
	rep.RemainingWorkdays = &wdRounded
	rep.PerWorkdayPercent = &perRounded

	if perWD < threshold {
		rep.Decision = "reserve"
		rep.Summary = fmt.Sprintf("%s 7d 剩 %.0f%%、剩 %.1f 工作日，工作日均 %.1f%%（<%.0f%%），留给自己用",
			client, rem7, wd, perWD, threshold)
		return rep
	}
	rep.Decision = "allow"
	rep.Summary = fmt.Sprintf("%s 7d 剩 %.0f%%、剩 %.1f 工作日，工作日均 %.1f%%（≥%.0f%%），可以派活",
		client, rem7, wd, perWD, threshold)
	return rep
}

func parseCodexRolloutQuota(path string, now time.Time) *clientQuota {
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return nil
	}
	start := info.Size() - quotaTailBytes
	if start < 0 {
		start = 0
	}
	if _, err := f.Seek(start, 0); err != nil {
		return nil
	}
	buf := make([]byte, info.Size()-start)
	n, err := f.Read(buf)
	if err != nil && n == 0 {
		return nil
	}
	lines := bytes.Split(buf[:n], []byte("\n"))
	for i := len(lines) - 1; i >= 0; i-- {
		line := lines[i]
		if !bytes.Contains(line, []byte(`"rate_limits"`)) {
			continue
		}
		var doc struct {
			Payload struct {
				RateLimits struct {
					Primary   *codexLimitWindow `json:"primary"`
					Secondary *codexLimitWindow `json:"secondary"`
				} `json:"rate_limits"`
			} `json:"payload"`
		}
		if json.Unmarshal(line, &doc) != nil {
			continue
		}
		q := &clientQuota{
			Client:    "codex",
			UpdatedAt: now.Unix(),
			Source:    path,
		}
		for _, w := range []*codexLimitWindow{doc.Payload.RateLimits.Primary, doc.Payload.RateLimits.Secondary} {
			if w == nil {
				continue
			}
			used := math.Max(0, math.Min(100, w.UsedPercent))
			qw := &quotaWindow{
				UsedPercent:   used,
				ResetsAt:      int64(w.ResetsAt),
				WindowMinutes: w.WindowMinutes,
			}
			switch w.WindowMinutes {
			case fiveHourMinutes:
				q.FiveHour = qw
			case weekMinutes:
				q.SevenDay = qw
			}
		}
		if q.FiveHour != nil || q.SevenDay != nil {
			return q
		}
	}
	return nil
}

type codexLimitWindow struct {
	UsedPercent   float64 `json:"used_percent"`
	ResetsAt      float64 `json:"resets_at"`
	WindowMinutes int     `json:"window_minutes"`
}

func scanLatestCodexQuota(now time.Time) *clientQuota {
	days, err := filepath.Glob(filepath.Join(codexSessionsRoot(), "*", "*", "*"))
	if err != nil || len(days) == 0 {
		return nil
	}
	sort.Strings(days)
	if len(days) > 2 {
		days = days[len(days)-2:]
	}
	type candidate struct {
		mtime time.Time
		path  string
	}
	var rollouts []candidate
	for _, d := range days {
		matches, _ := filepath.Glob(filepath.Join(d, "rollout-*.jsonl"))
		for _, m := range matches {
			if info, err := os.Stat(m); err == nil {
				rollouts = append(rollouts, candidate{mtime: info.ModTime(), path: m})
			}
		}
	}
	sort.Slice(rollouts, func(i, j int) bool { return rollouts[i].mtime.After(rollouts[j].mtime) })
	limit := 5
	if len(rollouts) < limit {
		limit = len(rollouts)
	}
	for _, r := range rollouts[:limit] {
		if q := parseCodexRolloutQuota(r.path, now); q != nil {
			return q
		}
	}
	return nil
}

func refreshCodexQuota(transcriptPath string, force bool) *clientQuota {
	quotaMu.Lock()
	if !force && time.Since(lastCodexRefresh) < codexRefreshMinGap {
		quotaMu.Unlock()
		return nil
	}
	lastCodexRefresh = time.Now()
	quotaMu.Unlock()

	now := time.Now()
	var q *clientQuota
	if transcriptPath != "" && strings.HasSuffix(transcriptPath, ".jsonl") {
		q = parseCodexRolloutQuota(transcriptPath, now)
	}
	if q == nil {
		q = scanLatestCodexQuota(now)
	}
	if q == nil {
		return nil
	}
	_ = saveClientQuota(q)
	if q.SevenDay != nil {
		_ = writeBeaconQuotaCache("codex", q, now)
	}
	return q
}

func loadQuotaStore() quotaStore {
	store := quotaStore{Clients: map[string]*clientQuota{}}
	data, err := os.ReadFile(quotaFilePath())
	if err != nil {
		return store
	}
	_ = json.Unmarshal(data, &store)
	if store.Clients == nil {
		store.Clients = map[string]*clientQuota{}
	}
	return store
}

func saveClientQuota(q *clientQuota) error {
	if q == nil || q.Client == "" {
		return nil
	}
	quotaMu.Lock()
	defer quotaMu.Unlock()
	store := loadQuotaStore()
	store.Clients[q.Client] = q
	if err := os.MkdirAll(stateRoot(), 0o700); err != nil {
		return err
	}
	return writeAtomicJSON(quotaFilePath(), store)
}

func writeBeaconQuotaCache(client string, q *clientQuota, now time.Time) error {
	dir := beaconQuotaDir()
	if _, err := os.Stat(dir); err != nil {
		return nil
	}
	doc := map[string]any{
		"schema":       fmt.Sprintf("beacon.%s-quota.v1", client),
		"used_percent": int(math.Round(q.SevenDay.UsedPercent)),
		"updated_at":   now.Unix(),
	}
	if q.SevenDay.ResetsAt > 0 {
		doc["reset_epoch"] = q.SevenDay.ResetsAt
	} else {
		doc["reset_epoch"] = nil
	}
	if q.FiveHour != nil {
		doc["used_5h_percent"] = int(math.Round(q.FiveHour.UsedPercent))
		if q.FiveHour.ResetsAt > 0 {
			doc["reset_5h_epoch"] = q.FiveHour.ResetsAt
		}
	}
	return writeAtomicJSON(filepath.Join(dir, client+"-quota.json"), doc)
}

func writeAtomicJSON(path string, value any) error {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(value); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), "tmp")
	if err != nil {
		return err
	}
	if _, err := tmp.Write(buf.Bytes()); err != nil {
		tmp.Close()
		os.Remove(tmp.Name())
		return err
	}
	if err := tmp.Close(); err != nil {
		os.Remove(tmp.Name())
		return err
	}
	return os.Rename(tmp.Name(), path)
}

func loadBeaconQuotaFallback(client string) *clientQuota {
	data, err := os.ReadFile(filepath.Join(beaconQuotaDir(), client+"-quota.json"))
	if err != nil {
		return nil
	}
	var doc struct {
		UsedPercent   *float64 `json:"used_percent"`
		ResetEpoch    *int64   `json:"reset_epoch"`
		Used5hPercent *float64 `json:"used_5h_percent"`
		Reset5hEpoch  *int64   `json:"reset_5h_epoch"`
		UpdatedAt     int64    `json:"updated_at"`
	}
	if json.Unmarshal(data, &doc) != nil || doc.UsedPercent == nil {
		return nil
	}
	q := &clientQuota{
		Client:    client,
		UpdatedAt: doc.UpdatedAt,
		Source:    "beacon-cache",
		SevenDay: &quotaWindow{
			UsedPercent:   *doc.UsedPercent,
			WindowMinutes: weekMinutes,
		},
	}
	if doc.ResetEpoch != nil {
		q.SevenDay.ResetsAt = *doc.ResetEpoch
	}
	if doc.Used5hPercent != nil {
		q.FiveHour = &quotaWindow{
			UsedPercent:   *doc.Used5hPercent,
			WindowMinutes: fiveHourMinutes,
		}
		if doc.Reset5hEpoch != nil {
			q.FiveHour.ResetsAt = *doc.Reset5hEpoch
		}
	}
	return q
}

func countActiveSessions(client string, now time.Time) int {
	paths, err := filepath.Glob(filepath.Join(stateRoot(), "sessions", "*.json"))
	if err != nil {
		return 0
	}
	count := 0
	for _, p := range paths {
		data, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		var doc struct {
			Client     string `json:"client"`
			State      string `json:"state"`
			ObservedAt string `json:"observed_at"`
		}
		if json.Unmarshal(data, &doc) != nil || doc.Client != client {
			continue
		}
		if doc.State != "working" && doc.State != "approval_requested" {
			continue
		}
		if ts, err := time.Parse("2006-01-02T15:04:05.000000+00:00", doc.ObservedAt); err == nil {
			if now.Sub(ts) <= 30*time.Minute {
				count++
			}
		}
	}
	return count
}

func runBudget(client string) ([]byte, error) {
	now := time.Now()
	store := loadQuotaStore()
	q := store.Clients[client]
	if q == nil || now.Unix()-q.UpdatedAt > 300 {
		if client == "codex" {
			if fresh := refreshCodexQuota("", true); fresh != nil {
				q = fresh
			}
		} else if fb := loadBeaconQuotaFallback(client); fb != nil {
			q = fb
		}
	}
	active := countActiveSessions(client, now)
	rep := evaluateBudget(client, q, active, now)
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(rep); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
