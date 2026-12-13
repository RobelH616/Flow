"""Shared test settings: the Obsidian layer's background sync is off (tests call obsidian_sync.sync directly)."""
import os

os.environ.setdefault("OBSIDIAN_SYNC_OFF", "1")
