"""Train and evaluate the synthetic child risk demonstration model."""

from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, ConfusionMatrixDisplay, make_scorer, recall_score
from sklearn.model_selection import GridSearchCV, train_test_split
from sklearn.pipeline import Pipeline

from .features import CLASSES, FEATURES, TARGET

ROOT = Path(__file__).resolve().parent

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    plt = None


def high_risk_recall(y_true: pd.Series, y_pred: pd.Series) -> float:
    """Calculate High-class recall as a binary one-vs-rest metric."""
    return recall_score(y_true == "High", y_pred == "High", zero_division=0)


def main() -> None:
    """Fit, evaluate, plot, and persist the model pipeline."""
    data_path = ROOT / "data" / "synthetic_children.csv"
    if not data_path.exists():
        raise FileNotFoundError(
            f"Dataset not found: {data_path}. Run "
            "python -m ai_service.app.risk_scoring.generate_data first."
        )
    data = pd.read_csv(data_path)
    X, y = data[FEATURES], data[TARGET]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=42
    )
    pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("classifier", RandomForestClassifier(
            n_estimators=200, class_weight="balanced_subsample", random_state=42, n_jobs=-1
        )),
    ])
    search = GridSearchCV(
        pipeline,
        param_grid={"classifier__max_depth": [8, 12, 16, None]},
        scoring={
            "accuracy": "accuracy",
            "high_recall": make_scorer(high_risk_recall),
        },
        refit="high_recall",
        cv=5,
        n_jobs=-1,
        return_train_score=False,
    )
    search.fit(X_train, y_train)
    best_index = search.best_index_
    cv_accuracy = search.cv_results_["mean_test_accuracy"][best_index]
    cv_accuracy_std = search.cv_results_["std_test_accuracy"][best_index]
    cv_high_recall = search.cv_results_["mean_test_high_recall"][best_index]
    print(f"5-fold CV accuracy (selected model): {cv_accuracy:.4f} (+/- {cv_accuracy_std:.4f})")
    print(f"5-fold CV High-risk recall: {cv_high_recall:.4f}")
    print(f"Selected parameters: {search.best_params_}")
    pipeline = search.best_estimator_
    predictions = pipeline.predict(X_test)
    print(f"Accuracy: {accuracy_score(y_test, predictions):.4f}")
    print("Classification report:")
    print(classification_report(y_test, predictions, labels=CLASSES, zero_division=0))
    matrix = confusion_matrix(y_test, predictions, labels=CLASSES)
    print("Confusion matrix (rows=true, columns=predicted; Low, Medium, High):")
    print(matrix)
    report = classification_report(y_test, predictions, labels=CLASSES, output_dict=True, zero_division=0)
    print(f"High-risk recall: {report['High']['recall']:.4f}")

    model_dir = ROOT / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    if plt is not None:
        disp = ConfusionMatrixDisplay(matrix, display_labels=CLASSES)
        disp.plot(cmap="Blues", values_format="d")
        plt.title("Synthetic Child Risk: Confusion Matrix")
        plt.tight_layout()
        plt.savefig(model_dir / "confusion_matrix.png", dpi=150)
        plt.close()

        importances = pipeline.named_steps["classifier"].feature_importances_
        importance = pd.Series(importances, index=FEATURES).sort_values()
        ax = importance.plot(kind="barh", figsize=(8, 6), color="slateblue")
        ax.set_title("Random Forest Feature Importance")
        ax.set_xlabel("Importance")
        plt.tight_layout()
        plt.savefig(model_dir / "feature_importance.png", dpi=150)
        plt.close()
    else:
        print("matplotlib is not installed; skipped training plots.")
    joblib.dump(pipeline, model_dir / "risk_model.joblib")
    print(f"Saved pipeline and plots to {model_dir}")


if __name__ == "__main__":
    main()
