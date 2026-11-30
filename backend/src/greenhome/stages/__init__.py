"""One module per pipeline stage; each exposes run() -> dict (the Stage Summary)."""

STAGES = {
    "s0": "greenhome.stages.s0_scaffold",
    "s1": "greenhome.stages.s1_ingest",
    "s2": "greenhome.stages.s2_canonical",
}
