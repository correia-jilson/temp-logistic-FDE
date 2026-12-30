# FDE Cold-Chain Incident Control Agent

An AI dispatch assistant for a refrigerated logistics fleet. A dispatcher asks a question in plain English, such as *"Which trucks are over 4 °C right now, and what does the SOP say to do?"*. A LangGraph agent then:

1. **queries fleet telemetry** stored in a legacy-style Microsoft SQL Server database,
2. **checks live weather and corridor conditions** for a GPS position through the Open-Meteo API,
3. **retrieves the relevant Standard Operating Procedure clauses** from a Pinecone vector index (RAG),

and writes up an operational answer. Every tool call and every answer is written to an audit table, and administrators can review that table in a separate tab of the Streamlit console.

The project shows how a Forward Deployed Engineer (FDE) would connect an LLM agent to messy enterprise data safely: through a read-only semantic view, a least-privilege database user and a full audit trail.

---

<img width="676" height="593" alt="image" src="https://github.com/user-attachments/assets/43f80346-8b3f-465f-b449-c6179fc5f37e" />


## Architecture

```
                         ┌──────────────────────────────┐
  Dispatcher ──────────► │  Streamlit UI  (src/ui.py)   │
                         │  • Dispatch Console (chat)   │
                         │  • Security & Audit Logs     │
                         └──────────────┬───────────────┘
                                        │ stream()
                         ┌──────────────▼───────────────┐
                         │ LangGraph agent              │
                         │ (src/orchestrator.py)        │
                         │                              │
                         │  START → reasoner ⇄ tools    │
                         │          (LLM)    (ToolNode) │
                         │  MemorySaver = chat memory   │
                         └──────────────┬───────────────┘
              ┌─────────────────────────┼─────────────────────────┐
              ▼                         ▼                         ▼
   query_telemetry_db        fetch_corridor_conditions   search_compliance_sop
   (SELECT only, read-only   (Open-Meteo REST API)       (Pinecone retriever,
    user USR_FDE_RO)                                       top-k = 2)
              │                                                   │
              ▼                                                   ▼
   MSSQL: FDE_VIEWS.VW_ACTIVE_FLEET                  Pinecone index
     └─ view over dbo.TBL_SC_FLEET_HIST_RAW           fde-sop-index-{local|openai}
                                                        └─ data/policy/*.md|txt|pdf|csv|xlsx
```

### Pluggable models

Settings in `.env` choose the models:

| Setting | Values | Effect |
|---|---|---|
| `Agent_llm` | `OPENAI` | `gpt-4o` |
| | `DEEPSEEK` | `deepseek-v4-flash` through the OpenAI-compatible endpoint at `api.deepseek.com` |
| | anything else (default) | local Ollama `qwen2.5:7b` |
| `Embeddings_model` | `OPENAI` | `OpenAIEmbeddings` (1536 dimensions), index `fde-sop-index-openai` |
| | `LOCAL` (default) | HuggingFace `Local_Embedding_Model` (default `BAAI/bge-m3`, 1024 dimensions), index `fde-sop-index-local` |

The two embedding modes write to **separate Pinecone indexes**, so you can switch between them without mixing vector dimensions.

---

## Repository layout

```
.
├── .streamlit/config.toml            # disables the file watcher (avoids torch reload issues)
├── data/
│   ├── source/data.txt               # link to the Kaggle source dataset
│   ├── raw/dynamic_supply_chain_logistics_dataset.csv   # ~32k hourly telemetry rows
│   ├── policy/Cold_Chain_Incident_SOP_v2.md             # SOP documents to embed
│   └── cache/ingestion_hash_cache.json                  # MD5s of documents already ingested
├── docs/
│   ├── instructions.md               # rough setup notes (Docker MSSQL, etc.)
│   └── SELECT COUNT(*) ... .sql      # quick row-count check
├── scripts/
│   ├── ingest_legacy_data.py         # CSV → legacy MSSQL table
│   ├── setup_security_and_view.sql   # schema, semantic view, read-only agent user
│   └── ingest_sop_pinecone.py        # incremental SOP → Pinecone ingestion
├── src/
│   ├── agent_tools.py                # the 3 LangChain tools
│   ├── orchestrator.py               # LangGraph state machine + CLI chat loop
│   ├── prompts/system_prompt.txt     # system prompt for the agent
│   └── ui.py                         # Streamlit console
└── requirements.txt
```

---

## Data pipeline

### 1. Legacy telemetry: `scripts/ingest_legacy_data.py`

Loads the Kaggle *Dynamic Supply Chain Logistics* CSV ([source](https://www.kaggle.com/datasets/datasetengineer/logistics-and-supply-chain-dataset)). It keeps 9 columns and renames them to cryptic names in the style of a 2000s enterprise system, to imitate a real legacy table:

| Original column | Legacy column | Semantic view column |
|---|---|---|
| `timestamp` | `TS_UTC` | `Timestamp` |
| `vehicle_gps_latitude` | `V_LAT` | `Latitude` |
| `vehicle_gps_longitude` | `V_LON` | `Longitude` |
| `iot_temperature` | `IOT_TEMP_VAL_C` | `Current_Temperature_C` |
| `cargo_condition_status` | `CGO_COND_CD` | `Cargo_Condition_Code` |
| `risk_classification` | `RISK_CLS_TXT` | `Risk_Classification` |
| `delay_probability` | `DELAY_PROB_DEC` | `Delay_Probability` |
| `port_congestion_level` | `PRT_CNG_LVL` | `Port_Congestion_Level` |
| `route_risk_level` | `RT_RSK_IDX` | `Route_Risk_Index` |

The result is written to `dbo.TBL_SC_FLEET_HIST_RAW` (replacing it if it exists) with the admin account. The script also adds a `SYS_INGEST_FLAG = 'Y'` column.

### 2. Security and semantic layer: `scripts/setup_security_and_view.sql`

- Creates the schema `FDE_VIEWS` and the view `FDE_VIEWS.VW_ACTIVE_FLEET`, which maps the legacy column names to readable English names (right-hand column above).
- Creates the login and user `USR_FDE_RO` for the agent.
- Grants `SELECT` **only** on the view, and explicitly denies `SELECT` on the raw table and `INSERT/UPDATE/DELETE/ALTER` on schema `dbo`.

This gives three layers of protection: the database denies writes, the tool rejects any query that doesn't start with `SELECT`, and the tool returns at most 10 rows.

> ⚠️ The bottom of this script holds **teardown statements** (`DROP VIEW / SCHEMA / USER / LOGIN`). Run only the top section to set up; if you run the whole file, it builds everything and then deletes it again.

### 3. SOP knowledge base: `scripts/ingest_sop_pinecone.py`

Reads every `.md`, `.txt`, `.pdf`, `.csv` and `.xlsx` file in `data/policy/` and sends it to Pinecone:

- **Chunking:** Markdown is split by headers first, then every format goes through a `RecursiveCharacterTextSplitter` (600 characters, 60 overlap). PDFs are processed page by page, and each CSV/XLSX row becomes one `col: val | …` document.
- **Incremental ingestion:** an MD5 hash of each file is stored in `data/cache/ingestion_hash_cache.json`. Unchanged files are skipped. A changed file has its old vectors deleted (filter `source_file`) before it is uploaded again. A file removed from the folder has its vectors deleted.
- **Self-healing index:** if an index exists with the wrong dimension for the selected embedding mode, the script deletes it and creates it again (serverless, AWS `us-east-1`, cosine).
- Chunks are uploaded in batches of 100 with fixed IDs (`<file>-chunk-<n>`) and metadata `source_file`, `file_format` and `document_type`.

The sample SOP (`Cold_Chain_Incident_SOP_v2.md`) sets the business rules the agent is expected to apply:

- **Cold-chain breach:** `IOT_TEMP_VAL_C > 4.0 °C`. Restart the cooling unit; if the ETA delay is over 1 hour, divert to emergency cold storage.
- **Port congestion:** `PRT_CNG_LVL > 7.0` at Long Beach/LA. Divert to the Inland Empire Overflow Depot (San Bernardino).
- **Escalation:** `High Risk` together with `DELAY_PROB_DEC > 0.65`. Escalate to the Tier 2 Logistics Manager.

---

## Agent tools (`src/agent_tools.py`)

| Tool | What it does |
|---|---|
| `query_telemetry_db(sql_query)` | Runs a T-SQL `SELECT` against `FDE_VIEWS.VW_ACTIVE_FLEET` as `USR_FDE_RO` and returns up to 10 rows as text. Any other statement is blocked. |
| `fetch_corridor_conditions(lat, lon)` | Calls Open-Meteo `current_weather` and reports temperature and wind speed, plus a heuristic congestion index (8.5/10 if wind > 10 km/h, otherwise 2.5/10). |
| `search_compliance_sop(query)` | Similarity search (k = 2) over the Pinecone SOP index. Returns each chunk with its source file and format. |

In the UI, the local HuggingFace embedding model is cached with `st.cache_resource`, so it loads only once per server process and not on every Streamlit rerun.

You can run `python src/agent_tools.py` to test each tool on its own.

## Orchestrator (`src/orchestrator.py`)

A minimal ReAct loop built with LangGraph:

```
START → reasoner ──(tool_calls?)──► tools ──► reasoner ──► … ──► END
```

- `AgentState` is a list of messages that grows through the `add_messages` reducer.
- `MemorySaver` keeps the history of each conversation (`thread_id`) in memory.
- Running `python src/orchestrator.py` starts a chat in the terminal (`Dispatcher >`) that loads `src/prompts/system_prompt.txt` as the system message.

## UI (`src/ui.py`)

A Streamlit app with a dark "cold store at night" theme and two modes:

- **Dispatch Console:** a chat interface. The answer streams in through the graph, and you can watch each step live: the tool chosen, the arguments the LLM generated (expandable JSON) and the raw tool output. Every step is also written to `FDE_VIEWS.AgentAuditLog`. Each browser session gets its own UUID `thread_id`, and *Purge Dispatch Workspace Session* resets it.
- **Security & Audit Logs:** after checking the admin credentials against `SQL_ADMIN_USER` / `SQL_ADMIN_PASSWORD`, it connects as admin and shows the audit table (`LogID, Timestamp, SessionID, NodeExecuted, ToolName, Content`).

---

## Setup

### Prerequisites

- Python 3.12
- Docker (to run SQL Server locally)
- [Microsoft ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server)
- A Pinecone API key
- One of: an OpenAI key, a DeepSeek key, or [Ollama](https://ollama.com) with `ollama pull qwen2.5:7b`

### 1. Start SQL Server

```bash
docker run --platform linux/amd64 \
  -e 'ACCEPT_EULA=Y' -e 'MSSQL_SA_PASSWORD=<strong-password>' \
  -p 1433:1433 -v mssql-data:/var/opt/mssql \
  --name legacy-mssql -d mcr.microsoft.com/mssql/server:2022-latest
```

If port 1433 is already in use: `lsof -i :1433`, then `docker rm -f legacy-mssql`.

### 2. Install dependencies

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install requests   # used by agent_tools.py, not listed in requirements.txt
```

### 3. Configure `.env`

```ini
# Keys
PINECONE_API_KEY=...
OPENAI_API_KEY=...          # if using OPENAI for the LLM or embeddings
DEEPSEEK_API_KEY=...        # if Agent_llm=DEEPSEEK

# Model selection
Agent_llm=DEEPSEEK          # OPENAI | DEEPSEEK | (anything else → Ollama)
Embeddings_model=LOCAL      # OPENAI | LOCAL
Local_Embedding_Model=BAAI/bge-m3

# SQL Server
SQL_SERVER_HOST=localhost
SQL_SERVER_PORT=1433
SQL_ADMIN_USER=sa
SQL_ADMIN_PASSWORD=<strong-password>
SQL_AGENT_USER=USR_FDE_RO
SQL_AGENT_PASSWORD=<agent-password>
```

`.env` is git-ignored.

### 4. Load the data and build the indexes

```bash
python scripts/ingest_legacy_data.py      # CSV → dbo.TBL_SC_FLEET_HIST_RAW
# Run the SETUP part of scripts/setup_security_and_view.sql as admin
# (Azure Data Studio, DBeaver, or the VS Code MSSQL extension; enable "Trust server certificate")
python scripts/ingest_sop_pinecone.py     # data/policy → Pinecone
```

Then create the audit table and let the agent write to it. This step isn't in the repository's SQL script yet; see *Known gaps* below:

```sql
CREATE TABLE FDE_VIEWS.AgentAuditLog (
    LogID        INT IDENTITY(1,1) PRIMARY KEY,
    Timestamp    DATETIME2      NOT NULL DEFAULT SYSUTCDATETIME(),
    SessionID    NVARCHAR(64)   NOT NULL,
    NodeExecuted NVARCHAR(64)   NOT NULL,
    ToolName     NVARCHAR(128)  NULL,
    Content      NVARCHAR(MAX)  NULL
);
GRANT INSERT ON FDE_VIEWS.AgentAuditLog TO USR_FDE_RO;
```

### 5. Run

```bash
streamlit run src/ui.py          # web console
# or
python src/orchestrator.py       # terminal chat
```

Example questions:

- *"Show me the 5 hottest readings in the fleet and tell me if any breach the cold-chain SOP."*
- *"Any High Risk shipments with delay probability above 0.65? What's the escalation rule?"*
- *"What are the corridor conditions at 33.77, -118.19?"*

---
