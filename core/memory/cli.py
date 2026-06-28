"""Minimal memory CLI — operate the store from a shell (inside jarvis-core).

    python -m core.memory.cli recall "what should I call you"
    python -m core.memory.cli list --kind fact
    python -m core.memory.cli learn  "my name is Sir"
    python -m core.memory.cli correct "actually my name is Bilal"
    python -m core.memory.cli forget "my name"
    python -m core.memory.cli rebuild
    python -m core.memory.cli feedback <memory_id> helpful --weight 1.0
    python -m core.memory.cli seed
    python -m core.memory.cli episode --objective "set up project X" --outcome success --quality 0.9
    python -m core.memory.cli procedure "deploy web" --content "1) build 2) up -d 3) check /ready"

``learn`` and ``correct`` both route through the same conservative extraction +
versioning pipeline (a restated value confirms, a changed value corrects).
"""

from __future__ import annotations

import argparse
import json
from typing import Optional

from core import db
from core.memory.config import get_memory_settings


def _scope(args) -> tuple[str, str]:
    s = get_memory_settings()
    return (getattr(args, "scope_type", None) or s.scope_type,
            getattr(args, "scope_id", None) or s.scope_id)


def _cmd_recall(args) -> int:
    from core.memory.retrieval import recall

    results = recall(args.query, scope=_scope(args), limit=args.limit,
                     exact_key=args.exact_key)
    for r in results:
        print(f"[{r['final_score']:.4f}] {r['kind']}/{r['canonical_key']} "
              f"(matched: {','.join(r['matched_by']) or '-'})\n    {r['content']}")
    if not results:
        print("(no matches)")
    return 0


def _cmd_list(args) -> int:
    scope = _scope(args)
    clauses = ["scope_type=%s", "scope_id=%s", "status=%s"]
    params = [scope[0], scope[1], args.status]
    if args.kind:
        clauses.append("kind=%s")
        params.append(args.kind)
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT kind, canonical_key, confidence, content FROM memory_records "
                f"WHERE {' AND '.join(clauses)} ORDER BY kind, canonical_key",
                params,
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    for kind, key, conf, content in rows:
        print(f"{kind}/{key} (conf {conf:.2f}): {content}")
    print(f"-- {len(rows)} record(s)")
    return 0


def _cmd_learn(args) -> int:
    from core.memory.store import learn_from_turn

    out = learn_from_turn(args.text, scope=_scope(args), source="cli")
    print(json.dumps(out, indent=2, default=str))
    return 0


def _cmd_forget(args) -> int:
    from core.memory.store import learn_from_turn

    text = args.text if args.text.lower().startswith("forget") else f"forget {args.text}"
    out = learn_from_turn(text, scope=_scope(args), source="cli")
    print(json.dumps(out, indent=2, default=str))
    return 0


def _cmd_rebuild(_args) -> int:
    from core.memory.rebuild import rebuild_projections

    print(json.dumps(rebuild_projections(), indent=2, default=str))
    return 0


def _cmd_feedback(args) -> int:
    from core.memory.store import record_feedback

    print(json.dumps(record_feedback(args.memory_id, args.kind, weight=args.weight,
                                     source="cli"), indent=2, default=str))
    return 0


def _cmd_seed(_args) -> int:
    from core.memory.seed import seed_locked_preferences

    print(json.dumps(seed_locked_preferences(), indent=2, default=str))
    return 0


def _cmd_retire_name(args) -> int:
    from core.memory.admin import retire_name

    out = retire_name(args.old, replacement=args.replacement)
    print(json.dumps(out, indent=2, default=str))
    return 0


def _cmd_episode(args) -> int:
    from core.memory.store import record_episode

    episode_id = record_episode(
        objective=args.objective, workflow_type=args.workflow, outcome=args.outcome,
        quality=args.quality, agent_role=args.agent_role, scope=_scope(args),
    )
    print(json.dumps({"status": "recorded", "episode_id": episode_id}, indent=2))
    return 0


def _cmd_procedure(args) -> int:
    from core.memory.store import learn_procedure

    out = learn_procedure(args.name, args.content, scope=_scope(args),
                          source_episode_id=args.episode)
    print(json.dumps(out, indent=2, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="core.memory.cli", description="JARVIS memory CLI")
    parser.add_argument("--scope-type", dest="scope_type")
    parser.add_argument("--scope-id", dest="scope_id")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("recall", help="hybrid recall")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--exact-key", dest="exact_key", default=None)
    p.set_defaults(func=_cmd_recall)

    p = sub.add_parser("list", help="list records")
    p.add_argument("--kind", default=None)
    p.add_argument("--status", default="active")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("learn", help="learn from text")
    p.add_argument("text")
    p.set_defaults(func=_cmd_learn)

    p = sub.add_parser("correct", help="correct (restate) a fact/preference")
    p.add_argument("text")
    p.set_defaults(func=_cmd_learn)  # same versioned pipeline

    p = sub.add_parser("forget", help="retract a memory")
    p.add_argument("text")
    p.set_defaults(func=_cmd_forget)

    p = sub.add_parser("rebuild", help="rebuild projections from events")
    p.set_defaults(func=_cmd_rebuild)

    p = sub.add_parser("feedback", help="record feedback on a record")
    p.add_argument("memory_id")
    p.add_argument("kind", choices=["confirmed", "helpful", "harmful"])
    p.add_argument("--weight", type=float, default=1.0)
    p.set_defaults(func=_cmd_feedback)

    p = sub.add_parser("seed", help="seed locked preferences (idempotent)")
    p.set_defaults(func=_cmd_seed)

    p = sub.add_parser(
        "retire-name",
        help="event-backed: correct the primary user.name + retract every other "
             "active row mentioning a name (idempotent; never mutates events)",
    )
    p.add_argument("old")
    p.add_argument("--replacement", default="Sir")
    p.set_defaults(func=_cmd_retire_name)

    p = sub.add_parser("episode", help="record a manually-judged episode")
    p.add_argument("--objective", required=True)
    p.add_argument("--workflow", default=None)
    p.add_argument("--outcome", default=None)
    p.add_argument("--quality", type=float, default=None)
    p.add_argument("--agent-role", dest="agent_role", default=None)
    p.set_defaults(func=_cmd_episode)

    p = sub.add_parser("procedure", help="manually create a procedure memory")
    p.add_argument("name")
    p.add_argument("--content", required=True)
    p.add_argument("--episode", default=None)
    p.set_defaults(func=_cmd_procedure)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
