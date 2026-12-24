"""Calculation-version registry and AS_WAS / LATEST_VERSION reproducibility checks."""

from app.market_data.replay.enums import VersionReproducibilityMode
from app.market_data.replay.schemas import CalculationVersionManifest


class CalculationVersionRegistry:
    """Tracks supported historical and current calculation versions."""

    def __init__(self) -> None:
        self._supported_versions: dict[str, set[str]] = {
            "pipeline_definition_version": {"2.4.1"},
            "stage_implementation_version": {"2.4.1"},
            "scoring_version": {"2.3.4"},
            "confirmation_version": {"2.3.5"},
            "aggregation_version": {"2.3.6"},
            "leaderboard_version": {"2.3.7"},
            "signal_rule_set_version": {"2.3.8"},
            "scheduler_window_version": {"2.4.3"},
            "replay_configuration_version": {"2.4.4"},
        }
        self._current = CalculationVersionManifest()

    def register_supported_version(self, component: str, version: str) -> None:
        self._supported_versions.setdefault(component, set()).add(version)

    def is_manifest_supported(self, manifest: CalculationVersionManifest) -> tuple[bool, list[str]]:
        missing: list[str] = []
        for field_name, val in manifest.model_dump().items():
            supported = self._supported_versions.get(field_name, set())
            if val not in supported:
                missing.append(f"{field_name}={val}")
        return len(missing) == 0, missing

    def list_supported(self) -> dict[str, list[str]]:
        return {k: sorted(v) for k, v in self._supported_versions.items()}

    def resolve_versions(
        self,
        *,
        mode: VersionReproducibilityMode,
        requested: CalculationVersionManifest | None,
        historical_manifest: CalculationVersionManifest | None,
    ) -> tuple[bool, CalculationVersionManifest, str | None]:
        """Resolve version manifest without silently falling back for AS_WAS."""
        if mode == VersionReproducibilityMode.LATEST_VERSION:
            if requested is not None:
                ok, missing = self.is_manifest_supported(requested)
                if not ok:
                    return False, requested, f"Unsupported requested versions: {', '.join(missing)}"
                return True, requested, None
            return True, self._current.model_copy(), None

        # AS_WAS mode: must have historical manifest and all versions must be supported
        target = requested or historical_manifest
        if target is None:
            return (
                False,
                self._current.model_copy(),
                "AS_WAS replay requires historical calculation version manifest, which is unavailable.",
            )
        ok, missing = self.is_manifest_supported(target)
        if not ok:
            return (
                False,
                target,
                f"AS_WAS historical calculation versions unavailable: {', '.join(missing)}",
            )
        return True, target, None
