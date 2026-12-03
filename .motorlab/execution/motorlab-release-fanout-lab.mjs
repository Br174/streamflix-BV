// Validation for the existing Release Fanout coordinator. No scheduler or writes.
const oid = (s) => typeof s === 'string' && /^[a-f0-9]{40}$/.test(s);
const valid = (t) => typeof t?.repository === 'string' &&
  /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(t.repository) &&
  typeof t.ref === 'string' && t.ref.trim() === t.ref && t.ref.length > 0;
const key = (t) => t.repository.toLowerCase() + ':' + t.ref;

export function evaluateReleaseFanout({ release, targets = [], receipts = [], verifiedInventory = false } = {}) {
  const block = (reason) => ({ status: 'BLOCKED', reason, targets: [] });
  if (verifiedInventory !== true || !Array.isArray(targets) || !Array.isArray(receipts) ||
      !/^\d{4}\.\d{2}\.\d{2}-r\d+$/.test(release ?? '')) {
    return block('FANOUT_INVENTORY_UNVERIFIED');
  }
  if (targets.some(t => !['default', 'active', 'archived', 'dormant'].includes(t?.kind))) {
    return block('FANOUT_TARGET_KIND_UNKNOWN');
  }
  const eligible = targets.filter(t => t.kind === 'default' || t.kind === 'active');
  if (!eligible.length || eligible.some(t => !valid(t) || !oid(t.head))) return block('FANOUT_TARGET_UNVERIFIED');
  const keys = new Set(eligible.map(key));
  if (keys.size !== eligible.length) return block('FANOUT_DUPLICATE_TARGET');
  const byKey = new Map();
  for (const receipt of receipts) {
    if (!valid(receipt) || !keys.has(key(receipt))) continue;
    const k = key(receipt);
    if (!byKey.has(k)) byKey.set(k, []);
    byKey.get(k).push(receipt);
  }
  const assessed = eligible.map(t => {
    const matches = byKey.get(key(t)) || [];
    const current = matches.filter(r => r.head === t.head && r.release === release && r.verified === true);
    let status;
    if (current.length) status = 'UPDATED_VERIFIED';
    else if (t.busy === true) status = 'PENDING_SAFE_BOUNDARY';
    else if (t.busy === false) status = 'READY';
    else status = 'BLOCKED';
    return { repository: t.repository, ref: t.ref, head: t.head, status };
  });
  const statuses = new Set(assessed.map(t => t.status));
  const status = statuses.has('BLOCKED') ? 'BLOCKED'
    : statuses.has('READY') ? 'IN_PROGRESS'
    : statuses.has('PENDING_SAFE_BOUNDARY') ? 'PENDING_SAFE_BOUNDARY'
    : 'COMPLETE';
  return { status, targets: assessed };
}
