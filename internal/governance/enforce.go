package governance

import (
	"context"
	"fmt"
	"time"
)

// enforceBindings re-asserts the operator-approved selector choices. Open-Box
// keeps its own selection store, so after a kernel reload or a manual click a
// curated pool can drift; the reconciler restores only the bound policies.
func (m *Manager) enforceBindings(parent context.Context) {
	m.mu.Lock()
	bindings := make(map[string]string, len(m.state.Bindings))
	for k, v := range m.state.Bindings {
		bindings[k] = v
	}
	enabled := m.settings.Enabled
	m.mu.Unlock()
	if !enabled || len(bindings) == 0 {
		return
	}
	ctx, cancel := context.WithTimeout(parent, 20*time.Second)
	defer cancel()
	proxies, err := m.client.proxies(ctx)
	if err != nil {
		return
	}
	fixed := 0
	for policy, target := range bindings {
		entry, ok := proxies[policy]
		if !ok || entry.Now == target || fixed >= 8 {
			continue
		}
		if err := m.client.selectGroup(ctx, policy, target); err != nil {
			continue
		}
		fixed++
		m.mu.Lock()
		m.appendEventLocked(time.Now().UTC(), "enforced", "info", fmt.Sprintf("%s 已回到受管工作池 %s", policy, target), "", "")
		_ = m.saveLocked()
		m.mu.Unlock()
	}
}
