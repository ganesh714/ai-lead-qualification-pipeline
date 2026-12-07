"""Repeatable evaluation harness comparing prompt variants on the 36-lead synthetic dataset."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from src.config import Settings
from src.crm import SQLiteCRM
from src.extractor import GeminiLeadExtractor, LeadExtractor, RuleBasedFallbackExtractor
from src.models import InstagramLeadPayload, LeadSource, ScoreLabel, WebsiteLeadPayload
from src.pipeline import LeadPipeline

LABELS = [ScoreLabel.HOT.value, ScoreLabel.WARM.value, ScoreLabel.COLD.value]


def load_dataset(path: str | Path) -> list[dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _precision_recall(matrix: dict[str, dict[str, int]], label: str) -> tuple[float, float]:
    tp = matrix[label][label]
    predicted_pos = sum(matrix[actual][label] for actual in LABELS)
    actual_pos = sum(matrix[label][pred] for pred in LABELS)
    precision = round(tp / predicted_pos, 4) if predicted_pos else 0.0
    recall = round(tp / actual_pos, 4) if actual_pos else 0.0
    return precision, recall


def evaluate_variant(
    dataset: list[dict[str, Any]],
    prompt_version: str,
    mode: str = "live",
    settings: Settings | None = None,
    throttle_seconds: float = 0.0,
) -> dict[str, Any]:
    """Run the entire end-to-end pipeline on `dataset` for one prompt variant."""
    cfg = settings or Settings()
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / f"eval_{prompt_version}.db")
        crm = SQLiteCRM(db_path)
        extractor: LeadExtractor = (
            GeminiLeadExtractor(cfg)
            if mode == "live"
            else RuleBasedFallbackExtractor()
        )
        pipeline = LeadPipeline(
            crm=crm,
            extractor=extractor,
            settings=cfg,
            fallback_on_llm_failure=True,
        )

        confusion: dict[str, dict[str, int]] = {
            actual: {pred: 0 for pred in LABELS} for actual in LABELS
        }

        score_total = 0
        score_correct = 0
        routing_total = 0
        routing_correct = 0
        dup_total = 0
        dup_correct = 0
        field_total = 0
        field_correct = 0

        latencies: list[float] = []
        costs: list[float] = []
        total_in_tokens = 0
        total_out_tokens = 0
        fallback_count = 0
        misclassified: list[dict[str, Any]] = []
        case_results: list[dict[str, Any]] = []

        for item in dataset:
            case_id = item["case_id"]
            source = item["source"]
            payload = item["payload"]
            expected = item["expected"]

            if source == LeadSource.INSTAGRAM.value:
                outcome = pipeline.process_instagram(
                    InstagramLeadPayload(**payload),
                    prompt_version=prompt_version,
                )
            else:
                outcome = pipeline.process_website(
                    WebsiteLeadPayload(**payload),
                    prompt_version=prompt_version,
                )

            if throttle_seconds > 0 and not outcome.idempotent_replay:
                time.sleep(throttle_seconds)

            if outcome.fallback_used:
                fallback_count += 1

            pred_label = outcome.lead.score.value if outcome.lead.score else None
            pred_route = outcome.scoring.routing_action.value if outcome.scoring else None
            exp_label = expected["score_label"]
            allowed_routes = expected["allowed_routes"]

            # Track score accuracy & confusion matrix (skip idempotent replay events)
            if exp_label is not None and not expected["expect_idempotent_replay"]:
                score_total += 1
                if pred_label in LABELS:
                    confusion[exp_label][pred_label] += 1
                if pred_label == exp_label:
                    score_correct += 1
                else:
                    misclassified.append(
                        {
                            "case_id": case_id,
                            "category": item["category"],
                            "expected_label": exp_label,
                            "predicted_label": pred_label,
                            "numeric_score": outcome.lead.numeric_score,
                            "confidence": outcome.lead.confidence,
                            "predicted_route": pred_route,
                            "reason": outcome.lead.reason,
                        }
                    )

            # Routing correctness
            if allowed_routes:
                routing_total += 1
                if pred_route in allowed_routes:
                    routing_correct += 1

            # Duplicate & idempotent replay correctness
            if item["category"] == "duplicates_repeats":
                dup_total += 1
                if (
                    outcome.deduplicated == expected["expect_deduplicated"]
                    and outcome.idempotent_replay == expected["expect_idempotent_replay"]
                ):
                    dup_correct += 1

            # Field extraction accuracy
            exp_fields = expected.get("fields")
            field_mismatches: dict[str, dict[str, Any]] = {}
            if exp_fields and outcome.lead.extracted_fields:
                ext = outcome.lead.extracted_fields
                for field_name, exp_val in exp_fields.items():
                    field_total += 1
                    actual_val = getattr(ext, field_name)
                    if actual_val == exp_val:
                        field_correct += 1
                    else:
                        field_mismatches[field_name] = {"expected": exp_val, "actual": actual_val}

            case_results.append(
                {
                    "case_id": case_id,
                    "category": item["category"],
                    "expected_label": exp_label,
                    "predicted_label": pred_label,
                    "numeric_score": outcome.lead.numeric_score,
                    "confidence": outcome.lead.confidence,
                    "expected_routes": allowed_routes,
                    "predicted_route": pred_route,
                    "deduplicated": outcome.deduplicated,
                    "idempotent_replay": outcome.idempotent_replay,
                    "fallback_used": outcome.fallback_used,
                    "field_mismatches": field_mismatches,
                }
            )

        # Aggregate latency & cost directly from recorded audit logs
        for log in crm.list_audit_logs():
            if log.latency_ms > 0:
                latencies.append(log.latency_ms)
            costs.append(log.estimated_cost_usd)
            total_in_tokens += log.input_tokens
            total_out_tokens += log.output_tokens

        crm.close()

    per_class = {}
    for lbl in LABELS:
        prec, rec = _precision_recall(confusion, lbl)
        per_class[lbl] = {"precision": prec, "recall": rec}

    lat_sorted = sorted(latencies)
    p95_idx = max(0, int(0.95 * (len(lat_sorted) - 1))) if lat_sorted else 0

    return {
        "prompt_version": prompt_version,
        "mode": mode,
        "model": cfg.gemini_model if mode == "live" else "deterministic-fallback",
        "dataset_size": len(dataset),
        "fallback_count": fallback_count,
        "overall_score_accuracy": round(score_correct / score_total, 4) if score_total else 0.0,
        "score_correct": score_correct,
        "score_total": score_total,
        "field_extraction_accuracy": round(field_correct / field_total, 4) if field_total else 0.0,
        "field_correct": field_correct,
        "field_total": field_total,
        "routing_correctness": round(routing_correct / routing_total, 4) if routing_total else 0.0,
        "routing_correct": routing_correct,
        "routing_total": routing_total,
        "duplicate_handling_correctness": round(dup_correct / dup_total, 4) if dup_total else 0.0,
        "dup_correct": dup_correct,
        "dup_total": dup_total,
        "confusion_matrix": confusion,
        "per_class_metrics": per_class,
        "hot_lead_recall": per_class["Hot"]["recall"],
        "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "p95_latency_ms": round(lat_sorted[p95_idx], 2) if lat_sorted else 0.0,
        "avg_cost_per_lead_usd": round(statistics.mean(costs), 6) if costs else 0.0,
        "total_cost_usd": round(sum(costs), 6),
        "total_input_tokens": total_in_tokens,
        "total_output_tokens": total_out_tokens,
        "misclassified": misclassified,
        "cases": case_results,
    }


def render_markdown_report(results: list[dict[str, Any]], dataset: list[dict[str, Any]]) -> str:
    """Format a readable Markdown report (Deliverable 5) from JSON evaluation metrics."""
    cat_counts: dict[str, int] = {}
    for row in dataset:
        cat_counts[row["category"]] = cat_counts.get(row["category"], 0) + 1

    lines = [
        "# 05 · Evaluation Report",
        "",
        f"> **Execution Mode:** `{results[0]['mode']}` | **Dataset Size:** {len(dataset)} synthetic events",
        "",
        "## 1. Dataset Composition",
        "",
        "| Category | Count |",
        "|---|---:|",
    ]
    for cat, cnt in cat_counts.items():
        lines.append(f"| `{cat}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 2. Variant Comparison Table",
            "",
            "| Variant | Model | Score Acc. | Hot Recall | Hot Prec. | Field Acc. | Routing Acc. | Dedup/Idem Acc. | Avg Latency (ms) | Avg Cost / Lead |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for res in results:
        hot_m = res["per_class_metrics"]["Hot"]
        lines.append(
            f"| `{res['prompt_version']}` | `{res['model']}` | "
            f"{res['overall_score_accuracy']:.1%} ({res['score_correct']}/{res['score_total']}) | "
            f"**{hot_m['recall']:.1%}** | {hot_m['precision']:.1%} | "
            f"{res['field_extraction_accuracy']:.1%} | "
            f"{res['routing_correctness']:.1%} | "
            f"{res['duplicate_handling_correctness']:.1%} | "
            f"{res['avg_latency_ms']:.1f} | "
            f"${res['avg_cost_per_lead_usd']:.6f} |"
        )

    best = max(
        results,
        key=lambda r: (
            r["hot_lead_recall"],
            r["overall_score_accuracy"],
            r["routing_correctness"],
            r["prompt_version"],
        ),
    )
    lines.extend(
        [
            "",
            "## 3. Selected Variant & Confusion Matrix",
            "",
            f"- **Winner:** `{best['prompt_version']}` (Hot Recall = **{best['hot_lead_recall']:.1%}**, Overall Accuracy = **{best['overall_score_accuracy']:.1%}**)",
            "- **How Hot-Lead Recall Was Protected:**",
            "  1. Threshold set at `Hot >= 65` so founders omitting formal budget on DM #1 still qualify.",
            "  2. Urgent in-scope leads scoring `50–64` trigger `hot_recall_guard` (targeted clarification or human handover instead of passive cooling).",
            "  3. Low-confidence (`< 0.60`) non-disqualified leads escalate to `Handed Over` rather than parking in `Cold`.",
            "",
            "### 3×3 Confusion Matrix (`Actual \\ Predicted`)",
            "",
            "| Actual \\ Predicted | Hot | Warm | Cold |",
            "|---|---:|---:|---:|",
        ]
    )
    cm = best["confusion_matrix"]
    for actual in LABELS:
        lines.append(f"| **{actual}** | {cm[actual]['Hot']} | {cm[actual]['Warm']} | {cm[actual]['Cold']} |")

    lines.extend(
        [
            "",
            "### Per-Class Precision & Recall",
            "",
            "| Class | Precision | Recall |",
            "|---|---:|---:|",
        ]
    )
    for lbl in LABELS:
        m = best["per_class_metrics"][lbl]
        lines.append(f"| **{lbl}** | {m['precision']:.1%} | {m['recall']:.1%} |")

    lines.extend(["", "## 4. Failure Analysis", ""])
    if not best["misclassified"]:
        lines.append("No score misclassifications occurred in this run.")
    else:
        lines.extend(
            [
                "| Case ID | Category | Expected | Predicted | Score | Conf. | Route | Reason |",
                "|---|---|---|---|---:|---:|---|---|",
            ]
        )
        for mis in best["misclassified"]:
            lines.append(
                f"| `{mis['case_id']}` | `{mis['category']}` | {mis['expected_label']} | "
                f"{mis['predicted_label']} | {mis['numeric_score']} | {mis['confidence']} | "
                f"`{mis['predicted_route']}` | {mis['reason']} |"
            )

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Prewise Lead Pipeline Evaluation Harness.")
    parser.add_argument("--dataset", default="eval/dataset.json")
    parser.add_argument("--variants", nargs="+", default=["v1", "v2"])
    parser.add_argument("--mode", choices=["auto", "live", "fallback"], default="auto")
    parser.add_argument("--throttle-seconds", type=float, default=None)
    parser.add_argument("--out-json", default="eval/results/latest_eval.json")
    parser.add_argument("--out-md", default="docs/05-evaluation-report.md")
    args = parser.parse_args()

    cfg = Settings()
    mode = args.mode
    if mode == "auto":
        mode = "live" if (cfg.gemini_api_key or os.getenv("GEMINI_API_KEY")) else "fallback"

    throttle = args.throttle_seconds
    if throttle is None:
        if mode != "live":
            throttle = 0.0
        elif len(cfg.api_keys) >= 4:
            throttle = 0.5
        else:
            throttle = 3.8

    dataset = load_dataset(args.dataset)
    results = [
        evaluate_variant(dataset, v, mode=mode, settings=cfg, throttle_seconds=throttle)
        for v in args.variants
    ]

    out_json_path = Path(args.out_json)
    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps({"results": results}, indent=2), encoding="utf-8")

    report_md = render_markdown_report(results, dataset)
    Path(args.out_md).write_text(report_md, encoding="utf-8")

    print(f"Evaluation complete in mode='{mode}' across {len(dataset)} events.")
    for r in results:
        print(
            f"  [{r['prompt_version']}] score_acc={r['overall_score_accuracy']:.1%} "
            f"hot_recall={r['hot_lead_recall']:.1%} routing={r['routing_correctness']:.1%} "
            f"fallbacks={r['fallback_count']} avg_latency={r['avg_latency_ms']}ms avg_cost=${r['avg_cost_per_lead_usd']}"
        )


if __name__ == "__main__":
    main()
