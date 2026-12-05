"""Callback-routing test DATA — one row per reachable callback prefix.

Separated from the test module on purpose: the routing table is declarative data
(one tuple per button), while the module that consumes it is executable logic.
Keeping them in one file trips the declarative/executable-mix gate, and the split
is also how this repo ships its other golden tables (databus/*_golden.py).

Row shape: (callback data, expected mock key OR None, edit-text marker OR None).
"""

from __future__ import annotations

ROUTING_CASES = [
    # nav / status cards
    ("main", "health.control_panel", None),
    ("menu_ops", None, "select an action"),
    ("quick_status", "health.quick_status", None),
    ("health", "health.health_dashboard", None),
    ("top", "server.top_processes", None),
    ("top_mem", "server.top_processes", None),
    ("uptime", "server.uptime_report", None),
    ("net", "server.network_report", None),
    ("certs", "server.cert_expiry", None),
    ("services", "server.services_report", None),
    # systemd restart flow
    ("restart_confirm_rmi-backend", "server.restart_service", None),
    ("restart_cancel", None, "Restart cancelled"),
    # docker ps / stats / prune
    ("dps", "docker.docker_ps_table", None),
    ("dstats", "docker.docker_stats_top", None),
    ("dprune", "docker.docker_disk_usage", None),
    ("dprune_confirm", None, "FINAL CONFIRMATION"),
    ("dprune_run", "docker.docker_prune", None),
    ("dprune_cancel", None, "Prune cancelled"),
    # ai / opencode
    ("oc_help", None, "OpenCode Integration"),
    ("ai_menu", "ai.list_models", None),
    ("oc_cancel", "ai.cancel_oc_prompt", None),
    # ops: help / status / disk / mem / chain
    ("alert_help", None, "Send Alert"),
    ("status", "ops.system_status", None),
    ("disk", "ops.disk_usage", None),
    ("mem", "ops.memory_report", None),
    ("chain", "ops.chain_status", None),
    # git + push all
    ("git_menu", None, "Git Status"),
    ("git_rmi-backend", "ops.git_status", None),
    ("push_all", None, "Confirm push all"),
    ("push_confirm", None, "FINAL CONFIRMATION"),
    ("push_confirm2", "ops.push_all_repos", None),
    ("push_cancel", None, "Push cancelled"),
    # docker management / compose
    ("docker", None, "Docker Management"),
    ("docker_ps", "ops.docker_ps", None),
    ("docker_stats", "ops.docker_stats", None),
    ("docker_restart_rmi-backend", "ops.docker_restart", None),
    ("compose_ps", "ops.docker_compose", None),
    ("compose_restart", "ops.docker_compose", None),
    # shell / service control
    ("shell_help", None, "Shell Execution"),
    ("svc_help", None, "Service Control"),
    ("svc_logs_menu", None, "Service Logs"),
    ("svc_logs_rmi-backend", "server.service_logs", None),
    ("drestart_menu", None, "Restart Container"),
    ("drestart_pick_rmi-postgres", None, "Confirm restart"),
    ("svc_stop_confirm_rmi-backend", "server.service_control", None),
    ("svc_stop_cancel", None, "cancelled"),
    ("svc_start_rmi-backend", "ops.service_control", None),
    ("svc_stop_rmi-backend", None, "Confirm stop"),
    ("drestart_confirm_rmi-postgres", "docker.docker_restart", None),
    ("drestart_cancel", None, "Container restart cancelled"),
    # backup
    ("backup_run_full_confirm", "ops.trigger_backup", None),
    ("backup_run_full_cancel", None, "backup cancelled"),
    ("backup_status", "ops.backup_status", None),
    ("backup_verify", "ops.backup_verify", None),
    ("backup_menu", None, "Backup Control"),
    ("admin_logs", "audit.recent_actions", None),
    ("backup", None, "Backup Control"),
    ("backup_run", "ops.trigger_backup", None),
    ("backup_db", "ops.trigger_backup", None),
    # deploy
    ("deploy", None, "Deploy Services"),
    ("deploy_cancel", None, "Deploy cancelled"),
    ("deploy_confirm2_backend", "ops.deploy_service", None),
    ("deploy_confirm_backend", None, "FINAL CONFIRMATION"),
    ("deploy_backend", None, "Confirm deploy"),
    # logs
    ("logs_menu", None, "View Logs"),
    ("logs_rmi-backend", "ops.docker_logs", None),
    # alerts / stats
    ("alerts", "health.health_dashboard", None),
    ("ragstats", "ops.rag_stats", None),
    ("news", "ops.news_feed", None),
    ("scanstats", "ops.scan_stats", None),
    ("indexer", "ops.indexer_status", None),
    ("quick", None, "Quick Operations"),
    # terminal
    ("term_enter", None, "/term"),
    ("term_quick_menu", "terminal.quick_commands_keyboard", None),
    ("term_quick_restart", "terminal.run_quick", None),
    ("term_exit", "terminal.exit_terminal", None),
    # ai model
    ("ai_model_gpt4", "ai.set_model", None),
    ("ai_clear", "ai.clear_history", None),
    ("admin_backups", "ops.backup_report", None),
    # bot management
    ("bot_stats", "bot.bot_stats", None),
    ("bot_users", "bot.bot_users", None),
    ("bot_broadcast_help", None, "Bot Broadcast"),
    ("bot_broadcasts", "bot.bot_broadcasts", None),
    ("bot_toggle_menu", None, "RugMunchBot Toggle"),
    ("bot_toggle_on", "bot.bot_toggle", None),
    ("bot_toggle_off", "bot.bot_toggle", None),
    ("bot_chat_on", "bot.bot_toggle_chat", None),
    ("bot_chat_off", "bot.bot_toggle_chat", None),
    # reboot
    ("reboot_confirm2_60", "server.schedule_reboot", None),
    ("reboot_confirm_60", None, "FINAL CONFIRMATION"),
    ("reboot_cancel", None, "Reboot cancelled"),
]
