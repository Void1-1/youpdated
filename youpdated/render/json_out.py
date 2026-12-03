from __future__ import annotations

import json
from datetime import datetime, timezone

from ..runner import RunResult


def render(result: RunResult) -> str:
    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "baseline": result.baseline,
        "baselined": [{"source": t.source, "key": t.key} for t in result.baselined],
        "counts": {
            "targets": len(result.targets),
            "fetched": result.total_fetched,
            "new": len(result.updates),
            "upcoming": len(result.announced),
            "ignored": result.ignored,
            "filtered": result.filtered,
            "pruned": result.pruned,
            "errors": len(result.errors),
        },
        # Resolved display names live on targets, expose them
        "targets": [
            {"source": t.source, "key": t.key, "label": t.display, "installed": t.versions.installed}
            for t in result.targets
        ],
        "updates": [u.to_dict() for u in result.updates],
        # Found not out yet, with `settings.notify_upcoming`
        "upcoming": [u.to_dict() for u in result.announced],
        "errors": [
            {"source": e.source, "target": e.target, "message": e.message}
            for e in result.errors
        ],
        "warnings": list(result.warnings),
        # Every item these listed was new, so older ones may be missing
        "gaps": [
            {"source": source, "key": key, "new": count}
            for (source, key), count in result.gaps.items()
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)
