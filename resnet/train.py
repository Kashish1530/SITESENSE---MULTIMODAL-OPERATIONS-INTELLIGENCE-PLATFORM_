"""Train and evaluate a ResNet-50 binary classifier (no_obstacles vs obstacles)."""

from __future__ import annotations

import argparse
import copy
import json
import random
import time
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    roc_auc_score,
)
from torch.utils.data import DataLoader
from torchvision import datasets, models, transforms
from torchvision.models import ResNet50_Weights

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


def set_seed(seed: int) -> None:
    """Set random seeds for reproducible training."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def build_transforms(image_size: int = 224) -> tuple[transforms.Compose, transforms.Compose]:
    """Create training (augmented) and evaluation image transforms."""
    train_transform = transforms.Compose(
        [
            transforms.RandomResizedCrop(image_size, scale=(0.75, 1.0)),
            transforms.RandomHorizontalFlip(p=0.5),
            transforms.RandomRotation(degrees=10),
            transforms.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.2, hue=0.04),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )
    eval_transform = transforms.Compose(
        [
            transforms.Resize(int(image_size * 256 / 224)),
            transforms.CenterCrop(image_size),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )
    return train_transform, eval_transform


def compute_class_weights(targets: list[int], num_classes: int) -> torch.Tensor:
    """Compute normalized inverse-frequency class weights for imbalanced datasets."""
    counts = np.bincount(targets, minlength=num_classes).astype(np.float64)
    counts = np.maximum(counts, 1.0)
    weights = len(targets) / (num_classes * counts)
    weights = weights / weights.mean()
    return torch.tensor(weights, dtype=torch.float32)


def build_resnet50(num_classes: int, dropout: float = 0.3, pretrained: bool = True) -> nn.Module:
    """Build a ResNet-50 model with a regularized binary classification head."""
    weights = ResNet50_Weights.IMAGENET1K_V2 if pretrained else None
    model = models.resnet50(weights=weights)
    in_features = model.fc.in_features
    model.fc = nn.Sequential(
        nn.Dropout(p=dropout),
        nn.Linear(in_features, num_classes),
    )
    return model


def set_trainable_stage(model: nn.Module, stage: str) -> None:
    """Freeze/unfreeze ResNet-50 layers for staged transfer learning."""
    for param in model.parameters():
        param.requires_grad = False

    if stage == "head":
        for param in model.fc.parameters():
            param.requires_grad = True
    elif stage == "finetune":
        for module_name in ("layer3", "layer4", "fc"):
            for param in getattr(model, module_name).parameters():
                param.requires_grad = True
    elif stage == "all":
        for param in model.parameters():
            param.requires_grad = True
    else:
        raise ValueError(f"Unknown training stage: {stage}")


def compute_metrics(
    y_true: list[int],
    y_pred: list[int],
    y_probs: list[list[float]],
    class_names: list[str],
) -> dict[str, Any]:
    """Compute classification metrics including macro-F1, ROC-AUC, and confusion matrix."""
    acc = float(accuracy_score(y_true, y_pred))
    macro_f1 = float(f1_score(y_true, y_pred, average="macro", zero_division=0))
    cm = confusion_matrix(y_true, y_pred, labels=list(range(len(class_names))))
    report = classification_report(
        y_true,
        y_pred,
        labels=list(range(len(class_names))),
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )

    roc_auc: float | None = None
    if len(class_names) == 2 and len(set(y_true)) == 2:
        pos_probs = [p[1] for p in y_probs]
        roc_auc = float(roc_auc_score(y_true, pos_probs))

    return {
        "accuracy": acc,
        "macro_f1": macro_f1,
        "roc_auc": roc_auc,
        "confusion_matrix": cm.tolist(),
        "classification_report": report,
    }


def run_epoch(
    model: nn.Module,
    loader: DataLoader,
    criterion: nn.Module,
    device: torch.device,
    class_names: list[str],
    optimizer: torch.optim.Optimizer | None = None,
) -> dict[str, Any]:
    """Run one training or evaluation epoch and return loss + metrics."""
    is_train = optimizer is not None
    model.train(is_train)

    total_loss = 0.0
    total_samples = 0
    all_targets: list[int] = []
    all_preds: list[int] = []
    all_probs: list[list[float]] = []

    with torch.set_grad_enabled(is_train):
        for images, targets in loader:
            images = images.to(device, non_blocking=True)
            targets = targets.to(device, non_blocking=True)

            if is_train:
                optimizer.zero_grad()

            logits = model(images)
            loss = criterion(logits, targets)

            if is_train:
                loss.backward()
                optimizer.step()

            probs = torch.softmax(logits, dim=1)
            preds = torch.argmax(probs, dim=1)

            batch_size = targets.size(0)
            total_loss += float(loss.item()) * batch_size
            total_samples += batch_size

            all_targets.extend(targets.cpu().tolist())
            all_preds.extend(preds.cpu().tolist())
            all_probs.extend(probs.detach().cpu().tolist())

    metrics = compute_metrics(all_targets, all_preds, all_probs, class_names)
    metrics["loss"] = total_loss / max(total_samples, 1)
    return metrics


def plot_training_curves(history: list[dict[str, Any]], output_path: Path) -> None:
    """Save loss, accuracy, and macro-F1 curves across epochs."""
    epochs = [row["epoch"] for row in history]
    train_loss = [row["train"]["loss"] for row in history]
    val_loss = [row["val"]["loss"] for row in history]
    train_acc = [row["train"]["accuracy"] for row in history]
    val_acc = [row["val"]["accuracy"] for row in history]
    train_f1 = [row["train"]["macro_f1"] for row in history]
    val_f1 = [row["val"]["macro_f1"] for row in history]

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))

    axes[0].plot(epochs, train_loss, label="Train Loss", marker="o", markersize=3)
    axes[0].plot(epochs, val_loss, label="Val Loss", marker="o", markersize=3)
    axes[0].set_title("Loss")
    axes[0].set_xlabel("Epoch")
    axes[0].legend()
    axes[0].grid(alpha=0.3)

    axes[1].plot(epochs, train_acc, label="Train Acc", marker="o", markersize=3)
    axes[1].plot(epochs, val_acc, label="Val Acc", marker="o", markersize=3)
    axes[1].set_title("Accuracy")
    axes[1].set_xlabel("Epoch")
    axes[1].set_ylim(0.0, 1.05)
    axes[1].legend()
    axes[1].grid(alpha=0.3)

    axes[2].plot(epochs, train_f1, label="Train Macro-F1", marker="o", markersize=3)
    axes[2].plot(epochs, val_f1, label="Val Macro-F1", marker="o", markersize=3)
    axes[2].set_title("Macro-F1")
    axes[2].set_xlabel("Epoch")
    axes[2].set_ylim(0.0, 1.05)
    axes[2].legend()
    axes[2].grid(alpha=0.3)

    plt.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def plot_confusion_matrix(cm: list[list[int]], class_names: list[str], output_path: Path) -> None:
    """Save a labeled confusion matrix heatmap."""
    cm_arr = np.array(cm)
    fig, ax = plt.subplots(figsize=(5.5, 4.8))
    im = ax.imshow(cm_arr, interpolation="nearest", cmap=plt.cm.Blues)
    ax.figure.colorbar(im, ax=ax)

    ax.set(
        xticks=np.arange(len(class_names)),
        yticks=np.arange(len(class_names)),
        xticklabels=class_names,
        yticklabels=class_names,
        ylabel="True Label",
        xlabel="Predicted Label",
        title="Test Confusion Matrix (ResNet-50)",
    )
    plt.setp(ax.get_xticklabels(), rotation=20, ha="right", rotation_mode="anchor")

    thresh = cm_arr.max() / 2.0 if cm_arr.size > 0 else 0.0
    for i in range(cm_arr.shape[0]):
        for j in range(cm_arr.shape[1]):
            ax.text(
                j,
                i,
                format(cm_arr[i, j], "d"),
                ha="center",
                va="center",
                color="white" if cm_arr[i, j] > thresh else "black",
                fontsize=12,
                fontweight="bold",
            )

    plt.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train ResNet-50 for obstacle classification.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/classification_dataset"),
        help="Root dataset directory containing train/val/test folders.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory to save model checkpoints, metrics, and plots.",
    )
    parser.add_argument("--image-size", type=int, default=224, help="Input image size.")
    parser.add_argument("--batch-size", type=int, default=16, help="Mini-batch size.")
    parser.add_argument("--epochs-head", type=int, default=8, help="Warmup epochs with frozen backbone.")
    parser.add_argument("--epochs-finetune", type=int, default=14, help="Fine-tuning epochs for layer3/layer4/fc.")
    parser.add_argument("--head-lr", type=float, default=1e-3, help="Learning rate for stage 1 head warmup.")
    parser.add_argument("--finetune-lr", type=float, default=5e-5, help="Base LR for backbone during stage 2.")
    parser.add_argument("--weight-decay", type=float, default=1e-4, help="AdamW weight decay.")
    parser.add_argument("--dropout", type=float, default=0.3, help="Dropout before final linear layer.")
    parser.add_argument("--num-workers", type=int, default=0, help="DataLoader worker count.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    set_seed(args.seed)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    train_tf, eval_tf = build_transforms(args.image_size)
    train_ds = datasets.ImageFolder(args.data_dir / "train", transform=train_tf)
    val_ds = datasets.ImageFolder(args.data_dir / "val", transform=eval_tf)
    test_ds = datasets.ImageFolder(args.data_dir / "test", transform=eval_tf)

    class_names = train_ds.classes
    print(f"Classes (class_to_idx): {train_ds.class_to_idx}")
    print(f"Split sizes -> train: {len(train_ds)}, val: {len(val_ds)}, test: {len(test_ds)}")

    class_weights = compute_class_weights(train_ds.targets, len(class_names)).to(device)
    print(f"Class weights: {dict(zip(class_names, [round(w, 4) for w in class_weights.tolist()]))}")

    train_loader = DataLoader(
        train_ds, batch_size=args.batch_size, shuffle=True, num_workers=args.num_workers
    )
    val_loader = DataLoader(
        val_ds, batch_size=args.batch_size, shuffle=False, num_workers=args.num_workers
    )
    test_loader = DataLoader(
        test_ds, batch_size=args.batch_size, shuffle=False, num_workers=args.num_workers
    )

    model = build_resnet50(num_classes=len(class_names), dropout=args.dropout, pretrained=True).to(device)
    criterion = nn.CrossEntropyLoss(weight=class_weights)

    history: list[dict[str, Any]] = []
    best_score: tuple[float, float] = (-1.0, -float("inf"))
    best_epoch = 0
    best_state = copy.deepcopy(model.state_dict())

    def run_stage(stage_name: str, num_epochs: int, optimizer: torch.optim.Optimizer, scheduler: Any, start_epoch: int) -> int:
        nonlocal best_score, best_epoch, best_state
        epoch_idx = start_epoch
        for local_epoch in range(1, num_epochs + 1):
            epoch_idx += 1
            t0 = time.time()
            train_metrics = run_epoch(model, train_loader, criterion, device, class_names, optimizer=optimizer)
            val_metrics = run_epoch(model, val_loader, criterion, device, class_names, optimizer=None)
            if scheduler is not None:
                scheduler.step()
            elapsed = time.time() - t0

            history.append(
                {
                    "epoch": epoch_idx,
                    "stage": stage_name,
                    "train": {
                        "loss": train_metrics["loss"],
                        "accuracy": train_metrics["accuracy"],
                        "macro_f1": train_metrics["macro_f1"],
                        "roc_auc": train_metrics["roc_auc"],
                    },
                    "val": {
                        "loss": val_metrics["loss"],
                        "accuracy": val_metrics["accuracy"],
                        "macro_f1": val_metrics["macro_f1"],
                        "roc_auc": val_metrics["roc_auc"],
                    },
                }
            )

            score = (val_metrics["macro_f1"], -val_metrics["loss"])
            marker = ""
            if score > best_score:
                best_score = score
                best_epoch = epoch_idx
                best_state = copy.deepcopy(model.state_dict())
                marker = " *best*"

            print(
                f"[{stage_name:8s}] Epoch {epoch_idx:02d} ({elapsed:5.1f}s) | "
                f"train loss={train_metrics['loss']:.4f} acc={train_metrics['accuracy']:.4f} f1={train_metrics['macro_f1']:.4f} | "
                f"val loss={val_metrics['loss']:.4f} acc={val_metrics['accuracy']:.4f} f1={val_metrics['macro_f1']:.4f}{marker}"
            )
        return epoch_idx

    current_epoch = 0
    if args.epochs_head > 0:
        set_trainable_stage(model, "head")
        head_optimizer = torch.optim.AdamW(
            model.fc.parameters(), lr=args.head_lr, weight_decay=args.weight_decay
        )
        head_scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            head_optimizer, T_max=args.epochs_head
        )
        current_epoch = run_stage("head", args.epochs_head, head_optimizer, head_scheduler, current_epoch)

    if args.epochs_finetune > 0:
        set_trainable_stage(model, "finetune")
        finetune_optimizer = torch.optim.AdamW(
            [
                {"params": model.layer3.parameters(), "lr": args.finetune_lr},
                {"params": model.layer4.parameters(), "lr": args.finetune_lr * 2.0},
                {"params": model.fc.parameters(), "lr": args.finetune_lr * 6.0},
            ],
            weight_decay=args.weight_decay,
        )
        finetune_scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            finetune_optimizer, T_max=args.epochs_finetune
        )
        run_stage("finetune", args.epochs_finetune, finetune_optimizer, finetune_scheduler, current_epoch)

    model.load_state_dict(best_state)
    checkpoint_path = args.output_dir / "resnet50_best.pth"
    torch.save(
        {
            "model_state_dict": best_state,
            "class_to_idx": train_ds.class_to_idx,
            "classes": class_names,
            "image_size": args.image_size,
            "dropout": args.dropout,
            "imagenet_mean": IMAGENET_MEAN,
            "imagenet_std": IMAGENET_STD,
            "best_epoch": best_epoch,
            "best_val_macro_f1": best_score[0],
            "best_val_loss": -best_score[1],
        },
        checkpoint_path,
    )
    print(
        f"\nSaved best checkpoint (epoch {best_epoch}, val macro-F1={best_score[0]:.4f}, "
        f"val loss={-best_score[1]:.4f}) -> {checkpoint_path}"
    )

    val_best_metrics = run_epoch(model, val_loader, criterion, device, class_names, optimizer=None)
    test_metrics = run_epoch(model, test_loader, criterion, device, class_names, optimizer=None)

    print("\n=== Best Model Validation Metrics ===")
    print(
        f"Loss: {val_best_metrics['loss']:.4f} | Accuracy: {val_best_metrics['accuracy']:.4f} | "
        f"Macro-F1: {val_best_metrics['macro_f1']:.4f} | ROC-AUC: {val_best_metrics['roc_auc']}"
    )

    print("\n=== Test Set Evaluation ===")
    print(
        f"Loss: {test_metrics['loss']:.4f} | Accuracy: {test_metrics['accuracy']:.4f} | "
        f"Macro-F1: {test_metrics['macro_f1']:.4f} | ROC-AUC: {test_metrics['roc_auc']}"
    )
    print("Confusion Matrix (rows=true, cols=pred):", test_metrics["confusion_matrix"])
    for cls_name in class_names:
        cls_rep = test_metrics["classification_report"][cls_name]
        print(
            f"  {cls_name:14s} -> precision={cls_rep['precision']:.4f}, "
            f"recall={cls_rep['recall']:.4f}, f1={cls_rep['f1-score']:.4f}, support={int(cls_rep['support'])}"
        )

    with (args.output_dir / "history.json").open("w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)

    results_payload = {
        "best_epoch": best_epoch,
        "classes": class_names,
        "class_to_idx": train_ds.class_to_idx,
        "val_metrics": val_best_metrics,
        "test_metrics": test_metrics,
    }
    with (args.output_dir / "test_metrics.json").open("w", encoding="utf-8") as f:
        json.dump(results_payload, f, indent=2)

    plot_training_curves(history, args.output_dir / "training_curves.png")
    plot_confusion_matrix(test_metrics["confusion_matrix"], class_names, args.output_dir / "confusion_matrix.png")
    print(f"\nSaved plots and JSON reports to {args.output_dir}")


if __name__ == "__main__":
    main()

