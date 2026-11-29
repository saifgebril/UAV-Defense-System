"""ARES ML: unsupervised anomaly scoring (kNN distance by default; LOF and Isolation Forest for comparison) that runs next to rules R1-R7.

Read-only: it only consumes telemetry records and emits alert dicts. It never sends a command.
"""
from .features import FEATURES, FeatureExtractor
from .model import MLDetector, detector_from_csv, train_model, load_model, save_model

__all__ = ["FEATURES", "FeatureExtractor", "MLDetector", "detector_from_csv", "train_model", "load_model", "save_model"]
