"""ares_agent: onboard safe-mode agent for the ARES UAV defense project (SITL only).

Runs next to the simulator on VM1. Detects GPS attacks locally, notices a lost ground link, and may request
ONE kind of command: a mode change to CIRCLE / RTL / LOITER / AUTO. See README / ONBOARD_AGENT_HOW_TO_RUN.md.
"""
from .agent import Agent, AttackTracker
from .config import AgentConfig, ConfigError, load_config
from .detectors import Detectors
from .policy import Decision, Situation, decide

__all__ = ["Agent", "AttackTracker", "AgentConfig", "ConfigError", "load_config", "Detectors", "Decision", "Situation", "decide"]
