"""Tests verifying evaluation dataset coverage and evaluation metrics runner."""

from eval.run_eval import evaluate_variant, load_dataset, render_markdown_report


def test_dataset_meets_all_minimum_category_counts():
    dataset = load_dataset("eval/dataset.json")
    assert len(dataset) >= 30

    counts: dict[str, int] = {}
    for item in dataset:
        counts[item["category"]] = counts.get(item["category"], 0) + 1

    assert counts["clearly_hot"] >= 5
    assert counts["clearly_warm"] >= 5
    assert counts["clearly_cold"] >= 5
    assert counts["ambiguous_incomplete"] >= 5
    assert counts["duplicates_repeats"] >= 3
    assert counts["adversarial_sensitive"] >= 4
    assert counts["noisy_real_world"] >= 3


def test_eval_runner_offline_smoke_and_report():
    dataset = load_dataset("eval/dataset.json")
    res = evaluate_variant(dataset, prompt_version="v2", mode="fallback")
    assert res["dataset_size"] == len(dataset)
    assert res["duplicate_handling_correctness"] == 1.0
    assert res["hot_lead_recall"] >= 0.80
    md = render_markdown_report([res], dataset)
    assert "Confusion Matrix" in md
    assert "Hot" in md
