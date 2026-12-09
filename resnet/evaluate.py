"""Evaluate the trained ResNet-50 checkpoint and print confusion matrices and metrics."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import torch
from torch.utils.data import DataLoader
from torchvision import datasets

from predict import IMAGE_EXTENSIONS, load_model
from train import compute_metrics, plot_confusion_matrix


def is_valid_image(path: str) -> bool:
    """Return True when file extension is a supported image format (including .jfif and .webp)."""
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def evaluate_split(
    model: torch.nn.Module,
    split_dir: Path,
    transform: Any,
    class_names: list[str],
    device: torch.device,
    batch_size: int = 16,
) -> tuple[dict[str, Any], list[int], list[int], list[list[float]], list[dict[str, Any]]]:
    """Run inference over an ImageFolder directory and return metrics plus misclassified samples."""
    dataset = datasets.ImageFolder(split_dir, transform=transform, is_valid_file=is_valid_image)
    expected_map = {name: idx for idx, name in enumerate(class_names)}
    if dataset.class_to_idx != expected_map:
        raise ValueError(
            f"Class mapping mismatch in {split_dir}: found {dataset.class_to_idx}, expected {expected_map}"
        )

    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)

    y_true: list[int] = []
    y_pred: list[int] = []
    y_probs: list[list[float]] = []

    with torch.no_grad():
        for images, targets in loader:
            images = images.to(device)
            logits = model(images)
            probs = torch.softmax(logits, dim=1)
            preds = torch.argmax(probs, dim=1)

            y_true.extend(targets.tolist())
            y_pred.extend(preds.cpu().tolist())
            y_probs.extend(probs.cpu().tolist())

    misclassified: list[dict[str, Any]] = []
    for (img_path, _), true_idx, pred_idx, prob_vec in zip(dataset.samples, y_true, y_pred, y_probs):
        if true_idx != pred_idx:
            misclassified.append(
                {
                    "image": img_path,
                    "true": class_names[true_idx],
                    "predicted": class_names[pred_idx],
                    "probabilities": {c: round(p, 4) for c, p in zip(class_names, prob_vec)},
                }
            )

    metrics = compute_metrics(y_true, y_pred, y_probs, class_names)
    metrics["num_samples"] = len(dataset)
    metrics["misclassified"] = misclassified
    return metrics, y_true, y_pred, y_probs, misclassified


def print_evaluation_block(title: str, metrics: dict[str, Any], class_names: list[str]) -> None:
    """Pretty-print accuracy, macro-F1, ROC-AUC, confusion matrix, and per-class scores."""
    print(f"\n=== {title} (n={metrics.get('num_samples', '?')}) ===")
    roc_str = f"{metrics['roc_auc']:.4f}" if metrics["roc_auc"] is not None else "N/A"
    print(
        f"Accuracy: {metrics['accuracy']:.4f} | "
        f"Macro-F1: {metrics['macro_f1']:.4f} | "
        f"ROC-AUC: {roc_str}"
    )

    cm = metrics["confusion_matrix"]
    col_w = max(len(name) for name in class_names) + 2
    header = "True \\ Pred".ljust(col_w) + "".join(name.rjust(col_w) for name in class_names)
    print("Confusion Matrix:")
    print(f"  {header}")
    for cls_name, row in zip(class_names, cm):
        row_str = cls_name.ljust(col_w) + "".join(str(val).rjust(col_w) for val in row)
        print(f"  {row_str}")

    print("Per-class Metrics:")
    report = metrics["classification_report"]
    for cls_name in class_names:
        r = report[cls_name]
        print(
            f"  {cls_name:14s} -> precision={r['precision']:.4f}, "
            f"recall={r['recall']:.4f}, f1={r['f1-score']:.4f}, support={int(r['support'])}"
        )

    misclassified = metrics.get("misclassified", [])
    if misclassified:
        print(f"Misclassified ({len(misclassified)}):")
        for item in misclassified:
            print(
                f"  - {item['image']} | true={item['true']} pred={item['predicted']} "
                f"| probs={item['probabilities']}"
            )
    elif "misclassified" in metrics:
        print("Misclassified: 0")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate trained ResNet-50 and print confusion matrix.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/classification_dataset"),
        help="Dataset directory (either split parent with train/val/test or direct folder with class subfolders).",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=Path("outputs/resnet50_best.pth"),
        help="Path to the trained checkpoint file.",
    )
    parser.add_argument(
        "--splits",
        nargs="+",
        default=["val", "test"],
        help="Dataset splits when --data-dir contains split folders.",
    )
    parser.add_argument("--batch-size", type=int, default=16, help="Evaluation batch size.")
    parser.add_argument("--save-json", type=Path, default=None, help="Optional path to save evaluation JSON.")
    parser.add_argument("--save-cm", type=Path, default=None, help="Optional path to save confusion matrix PNG.")
    parser.add_argument("--json", action="store_true", help="Output evaluation results as JSON.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, class_names, transform = load_model(args.checkpoint, device)

    direct_class_layout = any((args.data_dir / c).is_dir() for c in class_names) and not (
        (args.data_dir / args.splits[0]).is_dir()
    )

    results: dict[str, Any] = {}
    if direct_class_layout:
        metrics, _, _, _, _ = evaluate_split(
            model, args.data_dir, transform, class_names, device, batch_size=args.batch_size
        )
        label = args.data_dir.name
        results[label] = metrics
        overall_metrics = metrics
    else:
        combined_true: list[int] = []
        combined_pred: list[int] = []
        combined_probs: list[list[float]] = []

        for split in args.splits:
            split_dir = args.data_dir / split
            metrics, y_true, y_pred, y_probs, _ = evaluate_split(
                model, split_dir, transform, class_names, device, batch_size=args.batch_size
            )
            results[split] = metrics
            combined_true.extend(y_true)
            combined_pred.extend(y_pred)
            combined_probs.extend(y_probs)

        overall_metrics = compute_metrics(combined_true, combined_pred, combined_probs, class_names)
        overall_metrics["num_samples"] = len(combined_true)
        if len(args.splits) > 1:
            results[f"overall ({'+'.join(args.splits)})"] = overall_metrics

    if args.save_json is not None:
        args.save_json.parent.mkdir(parents=True, exist_ok=True)
        with args.save_json.open("w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)

    if args.save_cm is not None:
        args.save_cm.parent.mkdir(parents=True, exist_ok=True)
        plot_confusion_matrix(overall_metrics["confusion_matrix"], class_names, args.save_cm)

    if args.json:
        print(json.dumps(results, indent=2))
        return

    for key, val in results.items():
        print_evaluation_block(key, val, class_names)


if __name__ == "__main__":
    main()
