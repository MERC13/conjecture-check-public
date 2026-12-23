"""The public copy leaves out the safety screen's word list. Tests that need it are skipped there."""
from pathlib import Path

import pytest

NEEDS_SCREEN = {
    "test_build_real_item", "test_build_written_fills_data_inputs_only_for_restyled_items",
    "test_sources_keep_the_window_and_type_filters_and_a_seeded_order", "test_a_set_aside_source_moves_the_draw_on_without_reshuffling",
    "test_build_item_is_canonical_with_a_nonce_and_passes_format", "test_build_item_stores_the_exact_lineage",
    "test_finalise_needs_a_draft_and_a_passed_close_gate",
}


def pytest_collection_modifyitems(items):
    if (Path(__file__).resolve().parents[1] / "screen").is_dir():
        return
    for item in items:
        if getattr(item, "originalname", item.name) in NEEDS_SCREEN:
            item.add_marker(pytest.mark.skip(reason="needs the safety word list, which is not published"))
