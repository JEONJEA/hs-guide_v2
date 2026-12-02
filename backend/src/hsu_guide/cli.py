import argparse
import json
import logging
from pathlib import Path
from alembic.config import Config
from alembic import command
from hsu_guide.config.settings import Settings, BACKEND_ROOT, PROJECT_ROOT


def main():
    parser = argparse.ArgumentParser(prog="hsu-guide")
    sub = parser.add_subparsers(dest="command", required=True)
    server = sub.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8081)
    db = sub.add_parser("db")
    db.add_argument("action", choices=["upgrade", "baseline", "check", "clone"])
    db.add_argument("--source-container", default="hsu-guide-postgres-1")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--mode", choices=["rules", "retrieval", "full"], default="retrieval")
    evaluate.add_argument("--dataset", default=str(BACKEND_ROOT / "evaluation/datasets/hsu-rag-eval.yaml"))
    evaluate.add_argument("--output", default=str(PROJECT_ROOT / "docs/evaluation/v2-results"))
    evaluate.add_argument("--all", action="store_true")
    ingest = sub.add_parser("ingest", help="Register new PDFs from the configured folder once")
    ingest.add_argument(
        "--dry-run", action="store_true",
        help="Show what would happen; no DB/manifest writes and no model calls",
    )
    experiment = sub.add_parser("chunk-experiment", help="Isolated 15-setting / 60-row chunk retrieval grid")
    experiment.add_argument("--datasets", default=str(BACKEND_ROOT / "evaluation/datasets"))
    experiment.add_argument("--pdf-dir", default=str(PROJECT_ROOT / "docs/pdf"))
    experiment.add_argument("--output", default=str(PROJECT_ROOT / "docs/evaluation/chunk-experiment"))
    experiment.add_argument("--repeats", type=int, default=3)
    experiment.add_argument("--seed", type=int, default=20261010)
    experiment.add_argument("--audit-only", action="store_true", help="Verify originals, labels and token budget; no API calls")
    experiment.add_argument("--resume", action="store_true", help="Reuse completed settings with identical provenance")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.command == "serve":
        import uvicorn

        uvicorn.run("hsu_guide.api.app:create_app", factory=True, host=args.host, port=args.port)
        return
    if args.command == "ingest":
        from hsu_guide.services import build_services

        services = build_services(Settings.load())
        services.db.open()
        try:
            report = services.folder_sync.run(dry_run=args.dry_run)
        finally:
            services.db.close()
        for r in report.results:
            print(f"{r.action:<12} {r.reason:<28} {r.file}" + (f"  [{r.detail}]" if r.detail else ""))
        print(json.dumps({"dryRun": report.dry_run, **report.counts()}))
        if report.failed:
            raise SystemExit(1)
        return
    if args.command == "chunk-experiment":
        from hsu_guide.evaluation.runner import evaluate_chunk_grid

        report = evaluate_chunk_grid(
            Path(args.datasets), Path(args.pdf_dir), Path(args.output), repeats=args.repeats,
            seed=args.seed, audit_only=args.audit_only, resume=args.resume,
        )
        print(json.dumps({"status": report["status"], "output": args.output,
                          "plannedDocumentEmbeddingTokens": report["plannedDocumentEmbeddingTokens"]}))
        return
    if args.command == "evaluate":
        from hsu_guide.evaluation.runner import evaluate

        paths = (
            sorted((BACKEND_ROOT / "evaluation/datasets").glob("*.yaml"))
            if args.all
            else [Path(args.dataset)]
        )
        failed = False
        for path in paths:
            report = evaluate(path, args.mode, Path(args.output))
            failed = failed or report["summary"]["errorCount"] > 0
        if failed:
            raise SystemExit(1)
        return
    if args.action == "clone":
        from hsu_guide.infrastructure.clone import clone

        clone(args.source_container)
        return
    settings = Settings.load()
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    if args.action == "upgrade":
        command.upgrade(config, "head")
        return
    from hsu_guide.infrastructure.db import Database

    db = Database(settings)
    db.open()
    try:
        db.validate()
        inventory = db.query(
            "SELECT current_database() AS database, (SELECT count(*) FROM documents) AS documents, (SELECT count(*) FROM document_chunks) AS chunks, (SELECT count(*) FROM official_links) AS links"
        )[0]
        if args.action == "baseline":
            if not inventory["database"].startswith("hsu_guide_v2"):
                raise RuntimeError("Baseline is restricted to v2 DB")
            required = {
                "documents": {"processing_attempt", "processing_started_at", "file_hash", "status"},
                "document_chunks": {"embedding", "metadata", "page_start", "page_end"},
                "official_links": {"canonical_url", "aliases", "is_active"},
            }
            for table, columns in required.items():
                actual = {
                    r["column_name"]
                    for r in db.query(
                        "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%(table)s",
                        {"table": table},
                    )
                }
                if not columns <= actual:
                    raise RuntimeError("Schema baseline validation failed")
            command.stamp(config, "0001")
        print(json.dumps(inventory))
    finally:
        db.close()


if __name__ == "__main__":
    main()
