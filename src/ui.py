import os
import sys
import uuid
import json
import urllib
from pathlib import Path
from dotenv import load_dotenv
import streamlit as st
import pandas as pd
from sqlalchemy import create_engine, text
from langchain_core.messages import HumanMessage, ToolMessage

# ==========================================
# 1. IMMEDIATE PATH & ENVIRONMENT RESOLUTION
# ==========================================
script_dir = Path(__file__).resolve().parent  # points to src/
project_root = script_dir.parent              # climbs to project root

if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

load_dotenv(project_root / ".env")

# Import the compiled graph and tools list dynamically
from src.orchestrator import fde_agent

# ==========================================
# 2. SQL CREDENTIALS MAPPING FROM .ENV
# ==========================================
db_host = os.getenv("SQL_SERVER_HOST", "localhost")
db_port = os.getenv("SQL_SERVER_PORT", "1433")
db_user = os.getenv("SQL_AGENT_USER", "USR_FDE_RO")
db_password = os.getenv("SQL_AGENT_PASSWORD")

# Engine for the Agent to write logs using its standard credentials
connection_string = (
    f"DRIVER={{ODBC Driver 18 for SQL Server}};"
    f"SERVER={db_host},{db_port};"
    f"DATABASE=master;"
    f"UID={db_user};"
    f"PWD={db_password};"
    f"Encrypt=no;"
    f"TrustServerCertificate=yes;"
)

log_params = urllib.parse.quote_plus(connection_string)

log_engine = create_engine(f"mssql+pyodbc:///?odbc_connect={log_params}")

def write_audit_log(session_id, node_name, tool_name, content):
    """Silently writes agent execution traces to the SQL audit table using agent permissions."""
    try:
        with log_engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO FDE_VIEWS.AgentAuditLog (SessionID, NodeExecuted, ToolName, Content)
                VALUES (:session_id, :node_name, :tool_name, :content)
            """), {
                "session_id": session_id,
                "node_name": node_name,
                "tool_name": tool_name,
                "content": content
            })
            conn.commit()
    except Exception as e:
        print(f"Audit Log Failed (Silent): {e}")

# ==========================================
# 3. PAGE CONFIGURATION & ENTERPRISE THEME
# ==========================================
st.set_page_config(
    page_title="FDE Supply Chain Dispatch Console",
    page_icon="🧊",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.markdown("""
<style>
    /* ---------- Tokens: cold store at night, lit by amber marker lights ---------- */
    :root {
        --hold: #10212D;      /* page */
        --dock: #0B1822;      /* sidebar, code wells */
        --panel: #1A303F;     /* raised surfaces */
        --seam: #2C4657;      /* borders */
        --frost: #E4EEF2;     /* text */
        --haze: #9DB3BF;      /* secondary text */
        --ice: #8FD6E8;       /* interactive, agent requests */
        --marker: #F2A93B;    /* results, active state */
        --display: "Barlow Semi Condensed", "Arial Narrow", sans-serif;
    }

    /* ---------- Page ---------- */
    .stApp { background-color: var(--hold); color: var(--frost); }
    header[data-testid="stHeader"] { background: var(--hold); }
    .stMainBlockContainer { padding-top: 3.25rem; }
    .stMain h1 {
        font-family: var(--display); font-weight: 600; font-size: clamp(1.9rem, 3.2vw, 2.7rem);
        letter-spacing: -0.01em; line-height: 1.1; padding: 0 0 1.35rem; position: relative;
    }
    /* Thermal label strip: stepped cells from deep-frozen to ambient */
    .stMain h1::after {
        content: ""; position: absolute; left: 0; bottom: 0.35rem; height: 8px; width: min(100%, 30rem);
        background: linear-gradient(90deg,
            #2F6FA8 0 10%, #3C8ABF 0 20%, #55A5CF 0 30%, #72BFDC 0 40%, #8FD6E8 0 50%,
            #B5E0DE 0 60%, #D8DDB8 0 70%, #EBCB82 0 80%, #F0B95A 0 90%, #F2A93B 0);
        -webkit-mask: repeating-linear-gradient(90deg, #000 0 calc(10% - 3px), transparent 0 10%);
        mask: repeating-linear-gradient(90deg, #000 0 calc(10% - 3px), transparent 0 10%);
    }
    .stMain h3 { font-family: var(--display); font-weight: 600; font-size: 1.35rem; }
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--haze) !important; opacity: 1; }
    .stMain [data-testid="stCaptionContainer"] { font-size: 0.98rem; }
    .stMarkdown code {
        background-color: var(--dock) !important; color: var(--ice) !important;
        border: 1px solid var(--seam); border-radius: 4px; padding: 0.1em 0.4em;
        -webkit-box-decoration-break: clone; box-decoration-break: clone;
    }

    /* ---------- Sidebar ---------- */
    [data-testid="stSidebar"] { background-color: var(--dock); border-right: 1px solid var(--seam); }
    [data-testid="stSidebar"] h1 { font-family: var(--display); font-weight: 600; font-size: 1.65rem; padding: 0.25rem 0 0.5rem; }
    [data-testid="stSidebar"] hr { border-color: var(--seam); margin: 1rem 0; }

    /* System Mode radio, drawn as navigation rows */
    [data-testid="stSidebar"] .stElementContainer:has(.stRadio),
    [data-testid="stSidebar"] .stRadio, [data-testid="stSidebar"] .stRadio > div,
    [data-testid="stSidebar"] [role="radiogroup"], [data-testid="stSidebar"] [role="radiogroup"] > * { width: 100% !important; }
    [data-testid="stSidebar"] [role="radiogroup"] { gap: 0.3rem; }
    [data-testid="stSidebar"] [role="radiogroup"] label {
        width: 100%; margin: 0; padding: 0.6rem 0.75rem; border-radius: 6px;
        color: var(--haze); box-shadow: inset 3px 0 0 transparent; transition: background-color 120ms;
    }
    [data-testid="stSidebar"] [role="radiogroup"] label:hover { background: #13242F; }
    [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
        background: var(--panel); box-shadow: inset 3px 0 0 var(--marker);
    }
    [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p { color: var(--frost); font-weight: 600; }
    [data-testid="stSidebar"] [role="radiogroup"] label:has(input:focus-visible) { outline: 2px solid var(--ice); outline-offset: 2px; }

    /* ---------- Buttons ---------- */
    .stButton button, .stFormSubmitButton button { font-weight: 600; min-height: 2.75rem; transition: background-color 120ms, border-color 120ms; }
    .stButton button { background: transparent; border: 1px solid var(--seam); color: var(--haze); }
    [data-testid="stSidebar"] .stButton button { padding: 0.25rem 0.4rem; }
    [data-testid="stSidebar"] .stButton button p { font-size: 0.82rem; }
    .stButton button:hover { border-color: #E58A7B; color: #F3B5AA; background: rgba(229, 138, 123, 0.08); }
    .stFormSubmitButton button { background: var(--ice); border: 1px solid var(--ice); color: var(--dock); }
    .stFormSubmitButton button:hover { background: #B4E6F2; border-color: #B4E6F2; color: var(--dock); }
    button:focus-visible { outline: 2px solid var(--ice) !important; outline-offset: 2px; }

    /* ---------- Conversation ---------- */
    [data-testid="stChatMessage"] { background: transparent; padding: 1rem 0; gap: 0.9rem; }
    [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) {
        background: var(--panel); border-radius: 10px; padding: 0.85rem 1rem;
    }
    [data-testid^="stChatMessageAvatar"] { background: var(--ice); color: var(--dock); border-radius: 6px; }
    [data-testid^="stChatMessageAvatar"] * { color: inherit !important; }
    [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid^="stChatMessageAvatar"] {
        background: var(--seam); color: var(--frost);
    }
    [data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] :is(p, li) { max-width: 76ch; line-height: 1.6; }
    [data-testid="stChatMessage"] h3 { padding-top: 0.5rem; }
    [data-testid="stChatMessage"] table { font-variant-numeric: tabular-nums; display: block; width: fit-content; max-width: 100%; overflow-x: auto; }
    [data-testid="stChatMessage"] th { color: var(--haze); font-weight: 600; }
    [data-testid="stChatMessage"] :is(th, td) { white-space: nowrap; border-color: var(--seam) !important; padding: 0.5rem 0.9rem; }

    /* Tool traces and run status */
    [data-testid="stExpander"] details { background: rgba(11, 24, 34, 0.55); border: 1px solid var(--seam); border-radius: 6px; }
    [data-testid="stExpander"] summary:hover { color: var(--ice); }
    [data-testid="stExpander"] [data-testid="stExpander"] details { background: var(--dock); }

    /* ---------- Inputs ---------- */
    [data-testid="stBottom"] > div { background: var(--hold); }
    [data-testid="stChatInput"] > div { background: var(--panel); border: 1px solid #4A6A7D; border-radius: 10px; }
    [data-testid="stChatInput"] > div:focus-within { border-color: var(--ice); box-shadow: 0 0 0 1px var(--ice); }
    [data-testid="stChatInput"] textarea::placeholder { color: var(--haze); }
    [data-testid="stForm"] { background: rgba(11, 24, 34, 0.55); border: 1px solid var(--seam); border-radius: 10px; padding: 1.4rem; }

    @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
""", unsafe_allow_html=True)

# ==========================================
# 4. MULTI-USER STATE & THREAD MANAGEMENT
# ==========================================
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())

if "ui_messages" not in st.session_state:
    st.session_state.ui_messages = []

thread_config = {"configurable": {"thread_id": st.session_state.thread_id}}

# ==========================================
# 5. SIDEBAR NAVIGATION & METADATA
# ==========================================
with st.sidebar:
    st.image(str(script_dir / "image_L25X5q.png") if (script_dir / "image_L25X5q.png").exists() else """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#1A303F"/><g stroke="#8FD6E8" stroke-width="4" stroke-linecap="round" fill="none"><path d="M32 12v40M14.7 22l34.6 20M49.3 22L14.7 42"/><path d="M26 15l6 6 6-6M26 49l6-6 6 6"/></g><circle cx="32" cy="32" r="5.5" fill="#F2A93B"/></svg>""", width=65)
    st.title("FDE Command Center")
    
    app_mode = st.radio("System Mode", ["🧊 Dispatch Console", "🛡️ Security & Audit Logs"],
                        format_func=lambda mode: mode.replace("🧊", ":material/ac_unit:").replace("🛡️", ":material/shield:"))
    
    st.markdown("---")
    st.caption(f"Session Token: `{st.session_state.thread_id[:8]}...`")
    st.markdown(f"**Reasoning Architecture:** `{os.getenv('Agent_llm', 'DEEPSEEK')}`")
    
    st.markdown("---")
    if st.button(":material/delete: Purge Dispatch Workspace Session", use_container_width=True):
        st.session_state.ui_messages = []
        st.session_state.thread_id = str(uuid.uuid4())
        st.rerun()

# ==========================================
# 6. VIEW ROUTING (DISPATCH VS AUDIT)
# ==========================================

if app_mode == "🧊 Dispatch Console":
    # ------------------------------------------
    # TAB 1: CHAT UI & AGENT EXECUTION
    # ------------------------------------------
    st.title("Cold-Chain Incident Control Dashboard")
    st.caption("Production Data Engineering Pipeline • Real-Time Decision Optimization Platform")

    for entry in st.session_state.ui_messages:
        with st.chat_message(entry["role"], avatar=":material/person:" if entry["role"] == "user" else ":material/ac_unit:"):
            if "traces" in entry:
                for trace in entry["traces"]:
                    if trace["type"] == "tool_input":
                        st.markdown(f":blue[:material/bolt:] **Intent Recognized:** `{trace['name']}`")
                        with st.expander(f":blue[:material/login:] View Generated Input ({trace['name']})", expanded=False):
                            st.json(trace["args"])
                    elif trace["type"] == "tool_output":
                        with st.expander(f":orange[:material/logout:] View Raw Output ({trace['name']})", expanded=False):
                            st.code(trace["content"], language="text")
            st.markdown(entry["content"])

    if user_input := st.chat_input("Query fleet telemetry, corridor updates, or compliance thresholds..."):
        
        st.session_state.ui_messages.append({"role": "user", "content": user_input})
        with st.chat_message("user", avatar=":material/person:"):
            st.markdown(user_input)

        with st.chat_message("assistant", avatar=":material/ac_unit:"):
            final_response = ""
            current_traces = [] 
            
            with st.status(":material/neurology: Initializing Core Reasoner Node...", expanded=True) as status:
                events = fde_agent.stream(
                    {"messages": [HumanMessage(content=user_input)]}, 
                    config=thread_config,
                    stream_mode="updates"
                )
                
                for event in events:
                    for node_name, node_state in event.items():
                        
                        if node_name == "reasoner":
                            latest_msg = node_state["messages"][-1]
                            
                            # A. Intercept Tool Call Requests (Inputs)
                            if hasattr(latest_msg, "tool_calls") and latest_msg.tool_calls:
                                status.update(label=":material/neurology: Agent generated tool parameters...", expanded=True)
                                for tool_call in latest_msg.tool_calls:
                                    st.markdown(f":blue[:material/bolt:] **Intent Recognized:** `{tool_call['name']}`")
                                    with st.expander(f":blue[:material/login:] View Generated Input ({tool_call['name']})", expanded=False):
                                        st.json(tool_call['args'])
                                    
                                    current_traces.append({
                                        "type": "tool_input",
                                        "name": tool_call['name'],
                                        "args": tool_call['args']
                                    })
                                    
                                    write_audit_log(
                                        session_id=st.session_state.thread_id,
                                        node_name="reasoner",
                                        tool_name=tool_call['name'],
                                        content=json.dumps(tool_call['args'])
                                    )
                            
                            # B. Intercept Final Generation
                            if latest_msg.content:
                                final_response = latest_msg.content
                                status.update(label=":material/edit_note: Generating Operational Resolution Report...", expanded=True)
                                
                                write_audit_log(
                                    session_id=st.session_state.thread_id,
                                    node_name="reasoner_final",
                                    tool_name="LLM Text Synthesis",
                                    content=final_response
                                )
                                
                        elif node_name == "tools":
                            status.update(label=":material/build: Executing Enterprise Subsystem Tools...", expanded=True)
                            for msg in node_state.get("messages", []):
                                if isinstance(msg, ToolMessage):
                                    with st.expander(f":orange[:material/logout:] View Raw Output ({msg.name})", expanded=False):
                                        st.code(msg.content, language="text")
                                        
                                    current_traces.append({
                                        "type": "tool_output",
                                        "name": msg.name,
                                        "content": msg.content
                                    })
                                    
                                    write_audit_log(
                                        session_id=st.session_state.thread_id,
                                        node_name="tools",
                                        tool_name=msg.name,
                                        content=msg.content
                                    )
                
                status.update(label="Incident Matrix Evaluation Complete", state="complete", expanded=False)
                
            if final_response:
                st.markdown(final_response)
                st.session_state.ui_messages.append({
                    "role": "assistant",
                    "content": final_response,
                    "traces": current_traces
                })
            else:
                error_fallback = ":material/warning: Execution Timeout: System engine encountered an unresolved processing edge case."
                st.error(error_fallback)


elif app_mode == "🛡️ Security & Audit Logs":
    # ------------------------------------------
    # TAB 2: AUDIT LOG VIEWER (REQUIRES ADMIN CREDENTIALS FROM .ENV OR INPUT)
    # ------------------------------------------
    st.title("Enterprise Agent Audit Trail")
    st.caption("Secure database inspection of FDE_VIEWS.AgentAuditLog")
    
    st.markdown("### Database Authorization Gate")
    st.markdown("Enter high-privilege administrative credentials (defined in `.env` as `SQL_ADMIN_USER`) to query audit logs.")
    
    with st.form("admin_auth_form"):
        col1, col2 = st.columns(2)
        with col1:
            input_user = st.text_input("Admin Username", value=os.getenv("SQL_ADMIN_USER", ""))
        with col2:
            input_pass = st.text_input("Admin Password", type="password", value="")
            
        submit_admin = st.form_submit_button("Authenticate & Load Logs", use_container_width=True)

    if submit_admin:
        expected_admin_user = os.getenv("SQL_ADMIN_USER")
        expected_admin_pass = os.getenv("SQL_ADMIN_PASSWORD")
        
        if input_user == expected_admin_user and input_pass == expected_admin_pass:
            try:
                # Build an isolated admin connection string for viewing data
                admin_params = urllib.parse.quote_plus(
                    "DRIVER={ODBC Driver 18 for SQL Server};"
                    f"SERVER={db_host},{db_port};"
                    "DATABASE=master;"
                    f"UID={input_user};"
                    f"PWD={input_pass};"
                    "Encrypt=no;"
                    "TrustServerCertificate=yes;"
                )
                admin_engine = create_engine(f"mssql+pyodbc:///?odbc_connect={admin_params}")
                
                with admin_engine.connect() as conn:
                    query = """
                        SELECT LogID, Timestamp, SessionID, NodeExecuted, ToolName, Content 
                        FROM FDE_VIEWS.AgentAuditLog 
                        ORDER BY Timestamp DESC
                    """
                    df = pd.read_sql(query, conn)
                
                st.success(":material/check_circle: Authenticated successfully as Admin.")
                
                if not df.empty:
                    st.dataframe(
                        df,
                        column_config={
                            "LogID": st.column_config.NumberColumn("ID", format="%d"),
                            "Timestamp": st.column_config.DatetimeColumn("Execution Time", format="DD/MM/YYYY-h:mm a"),
                            "SessionID": "Session Token",
                            "NodeExecuted": "Graph Node",
                            "ToolName": "Tool Triggered",
                            "Content": "Raw Payload Data"
                        },
                        hide_index=True,
                        use_container_width=True,
                        height=600
                    )
                else:
                    st.info("No audit logs found in the database. Run a query in the Dispatch Console first.")
                    
            except Exception as e:
                st.error(f"Database Query Failed: {e}")
        else:
            st.error(":material/error: Invalid Administrator Credentials.")