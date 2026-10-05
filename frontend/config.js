window.REPLICA_CONFIG = {
  systemName: "ULTRON REPLICA // V0.50",
  accent: "#22ff88",
  accentSoft: "#0d8f52",
  background: "#020705",
  refreshMs: 900,
  modules: [
    { id: "map", label: "ECOSYSTEM MAP" },
    { id: "commander", label: "COMMANDER PROMPT" },
    { id: "passive", label: "PASSIVE LAUNCH" },
    { id: "cash", label: "ACTIVE CASH" },
    { id: "launch", label: "PRODUCTION LAUNCH" },
    { id: "mission", label: "MISSION CONTROL" },
    { id: "automation", label: "AUTOMATION BAY" },
    { id: "revenue", label: "PRICE MARKETING REVENUE" },
    { id: "conversion", label: "CLIENT CONVERSION" },
    { id: "workspace", label: "WORKSPACE" },
    { id: "evidence", label: "EVIDENCE" },
    { id: "memory", label: "MEMORY" },
    { id: "triggers", label: "TRIGGERS" },
    { id: "etsy", label: "ETSY PRODUCTION" },
    { id: "output", label: "AUTONOMOUS OUTPUT" },
    { id: "competitor", label: "COMPETITOR LAB" },
    { id: "outbox", label: "OUTBOX" },
    { id: "history", label: "RUN HISTORY" },
    { id: "agents", label: "AGENTS" },
    { id: "power", label: "POWER CONSOLE" },
    { id: "actions", label: "RECIPE BAY / ACTIONS" },
    { id: "system", label: "SYSTEM" }
  ],
  agents: [
    { id: "oracle", name: "ORACLE", role: "Research / intelligence", status: "IDLE", model: "SIMULATION" },
    { id: "vector", name: "VECTOR", role: "Analysis / strategy", status: "IDLE", model: "SIMULATION" },
    { id: "forge", name: "FORGE", role: "Production / build", status: "IDLE", model: "SIMULATION" },
    { id: "watchdog", name: "WATCHDOG", role: "QA / verification", status: "IDLE", model: "SIMULATION" },
    { id: "shipper", name: "SHIPPING", role: "Approved delivery / packaging", status: "IDLE", model: "SIMULATION" }
  ]
};