import pytest
import yaml

from conftest import REPO
from hmai.knowledge.base import KnowledgeBase


def test_real_knowledge_loads_and_is_consistent():
    kb = KnowledgeBase(REPO / "data" / "knowledge")
    ids = [a.id for a in kb.activities]
    assert "care_cow" in ids and "talk_lumina" in ids and "talk_celia" in ids
    talk = kb.activity("talk_lumina")
    assert talk.routine == "talk_lumina" and talk.location == "lumina_spot" and talk.effects["talk"] == "lumina"
    counts = kb.status_counts()
    assert counts["hypothesis"] >= 1 and counts["sourced"] >= 1
    assert kb.days_per_season() == 10
    assert all(f.get("sources") for f in kb.facts() if f["status"] == "sourced")
    assert kb.activity("save_game").saves_game


def test_invalid_status_rejected(tmp_path):
    (tmp_path / "game.yaml").write_text(yaml.safe_dump({"facts": [{"id": "x", "text": "y", "status": "certain"}]}))
    (tmp_path / "activities.yaml").write_text("activities: []")
    with pytest.raises(ValueError, match="Status"):
        KnowledgeBase(tmp_path)


def test_unknown_reference_rejected(tmp_path):
    (tmp_path / "game.yaml").write_text("facts: []")
    (tmp_path / "activities.yaml").write_text(yaml.safe_dump({"activities": [
        {"id": "a", "category": "rest", "knowledge": ["missing"]}]}))
    with pytest.raises(ValueError, match="inexistente"):
        KnowledgeBase(tmp_path)


def test_goal_weights_multiply():
    kb = KnowledgeBase(REPO / "data" / "knowledge")
    w = kb.category_weights()
    assert w["economy"] > 1.0 and w["rest"] == 1.0
