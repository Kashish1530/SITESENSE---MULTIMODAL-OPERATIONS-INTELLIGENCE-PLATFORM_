"""Run inference with the trained ResNet-50 obstacle classifier."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def load_model(checkpoint_path: Path, device: torch.device) -> tuple[nn.Module, list[str], transforms.Compose]:
    """Load the trained ResNet-50 model, class names, and preprocessing transform."""
    ckpt = torch.load(checkpoint_path, map_location=device, weights_only=True)
    classes: list[str] = ckpt["classes"]
    image_size: int = int(ckpt.get("image_size", 224))
    dropout: float = float(ckpt.get("dropout", 0.3))
    mean = tuple(ckpt.get("imagenet_mean", (0.485, 0.456, 0.406)))
    std = tuple(ckpt.get("imagenet_std", (0.229, 0.224, 0.225)))

    model = models.resnet50(weights=None)
    model.fc = nn.Sequential(
        nn.Dropout(p=dropout),
        nn.Linear(model.fc.in_features, len(classes)),
    )
    model.load_state_dict(ckpt["model_state_dict"])
    model.to(device)
    model.eval()

    transform = transforms.Compose(
        [
            transforms.Resize(int(image_size * 256 / 224)),
            transforms.CenterCrop(image_size),
            transforms.ToTensor(),
            transforms.Normalize(mean, std),
        ]
    )
    return model, classes, transform


def collect_images(target: Path) -> list[Path]:
    """Collect a single image or all supported images inside a directory."""
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
    raise FileNotFoundError(f"Input path not found: {target}")


def predict_images(
    model: nn.Module,
    classes: list[str],
    transform: transforms.Compose,
    image_paths: list[Path],
    device: torch.device,
) -> list[dict[str, object]]:
    """Run batch-free inference across a list of image paths."""
    results: list[dict[str, object]] = []
    with torch.no_grad():
        for path in image_paths:
            with Image.open(path) as img:
                tensor = transform(img.convert("RGB")).unsqueeze(0).to(device)
            logits = model(tensor)
            probs = torch.softmax(logits, dim=1).squeeze(0).cpu().tolist()
            pred_idx = int(max(range(len(probs)), key=lambda i: probs[i]))
            results.append(
                {
                    "image": str(path),
                    "prediction": classes[pred_idx],
                    "confidence": round(float(probs[pred_idx]), 4),
                    "probabilities": {cls: round(float(p), 4) for cls, p in zip(classes, probs)},
                }
            )
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Predict obstacles using trained ResNet-50.")
    parser.add_argument("input", type=Path, help="Path to an image file or directory of images.")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=Path("outputs/resnet50_best.pth"),
        help="Path to the trained checkpoint file.",
    )
    parser.add_argument("--json", action="store_true", help="Print predictions as JSON.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, classes, transform = load_model(args.checkpoint, device)
    images = collect_images(args.input)
    if not images:
        raise ValueError(f"No supported images found in: {args.input}")

    predictions = predict_images(model, classes, transform, images, device)
    if args.json:
        print(json.dumps(predictions, indent=2))
        return

    for item in predictions:
        print(f"{item['image']} -> {item['prediction']} (conf={item['confidence']:.4f}) | {item['probabilities']}")


if __name__ == "__main__":
    main()

