import json

from uov_mcp.coverage import build_video_analysis_coverage, normalized_video_title
from uov_mcp.config import UovConfig
from uov_mcp.jsonio import write_json


def test_normalized_video_title_removes_release_date():
    assert normalized_video_title("archive/input/Foo Bar (ABC)-01-02-2026.mp4") == "foobarabc"


def test_coverage_dedupes_and_prioritizes_canonical(tmp_path):
    mapping = {
        "records": [
            {
                "video_path": "output/archive/a/input/Foo (ABC)-01-02-2026.mp4",
                "video_title_from_filename": "Foo (ABC)",
                "matches": [{"canonical_record_paths": ["results/trades/ABC-2026-02-01.json"]}],
            },
            {
                "video_path": "output/archive/b/input/Foo (ABC)-01-02-26.mp4",
                "video_title_from_filename": "Foo (ABC)",
                "matches": [{"transcript_path": "output/archive/b/output/z2LLM/ABC/transcript.json"}],
            },
            {
                "video_path": "output/archive/a/input/Bar (XYZ)-03-02-2026.mp4",
                "video_title_from_filename": "Bar (XYZ)",
                "matches": [{"consolidated_paths": ["output/consolidated/x.json"]}],
            },
        ]
    }
    config = UovConfig({"paths": {}}, root=tmp_path)
    mapping_path = write_json(tmp_path / "mapping.json", mapping)
    output_path = tmp_path / "coverage.json"

    payload = build_video_analysis_coverage(mapping_path, output_path, config=config)

    assert payload["archived_video_file_count"] == 3
    assert payload["unique_video_count"] == 2
    assert payload["canonical_count"] == 1
    assert payload["needs_analysis_count"] == 1
    assert json.loads(output_path.read_text())["duplicate_group_count"] == 1
