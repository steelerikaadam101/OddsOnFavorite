import json, os, re, requests, streamlit as st

HEADERS = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}
MANUAL_FILE = "data/vsin_dk_cleatz_manual.json"

LEAGUES = ["NFL", "NBA", "NHL", "MLB", "NCAAF", "NCAAB"]

def load_manual():
    if os.path.exists(MANUAL_FILE):
        try:
            return json.load(open(MANUAL_FILE))
        except Exception:
            pass
    return {}

def save_manual(data):
    os.makedirs("data", exist_ok=True)
    json.dump(data, open(MANUAL_FILE, "w"))

@st.cache_data(ttl=900, show_spinner=False)
def pull_vsin_dk_cleatz_only(league_code):
    slug = league_code.lower()
    parsed = {}
    vsin_base = "https://" + "vsin.com"
    dk_base = "https://" + "dknetwork." + "draftkings.com"
    cleatz_base = "https://" + "cleatz.com"
    sources = [
        ("VSiN", f"{vsin_base}/{slug}/"),
        ("DraftKings Network", f"{dk_base}/{slug}-betting-splits/"),
        ("Cleatz", f"{cleatz_base}/{slug}/betting-splits"),
    ]
    for src_name, url in sources:
        try:
            r = requests.get(url, headers=HEADERS, timeout=6)
            if r.status_code == 200 and "%" in r.text:
                txt = re.sub(r"<[^>]+>", " ", r.text)
                txt = re.sub(r"\s+", " ", txt)
                blocks = re.findall(r"([A-Z][a-zA-Z\.\s]{2,22})\s+(\d{1,2})%\s+(\d{1,2})%\s+(\d{1,2})%\s+(\d{1,2})%", txt)
                for team_raw, b1, m1, b2, m2 in blocks:
                    key = team_raw.strip().lower()
                    if key not in parsed:
                        parsed[key] = {
                            "source": src_name,
                            "sp_b": int(b1),
                            "sp_m": int(m1),
                            "tot_b": int(b2),
                            "tot_m": int(m2),
                            "ml_b": int(b1),
                            "ml_m": int(m1),
                        }
        except Exception:
            pass
    return parsed

def show_vsin_dk_cleatz():
    st.subheader("📊 VSiN • DraftKings • Cleatz — Money & Ticket %")
    st.caption("Dedicated VSiN, DraftKings Network & Cleatz feed + bulk paste & manual entry.")
    if not os.path.exists("data/live_slate.json"):
        st.info("Tap **⚡ Scan Now** at the top first to load today's games.")
        return

    games = json.load(open("data/live_slate.json")).get("games", [])
    manual = load_manual()

    with st.expander("📋 Quick-Paste VSiN / DraftKings / Cleatz Table (Auto-Fills Games)"):
        raw_paste = st.text_area("Copy & paste splits text from VSiN, DraftKings Network, or Cleatz here:", height=90, key="vdc_paste_box")
        if st.button("⚡ Apply Pasted Splits", use_container_width=True, key="vdc_apply_btn") and raw_paste.strip():
            lines = re.sub(r"\s+", " ", raw_paste)
            hits = re.findall(r"([A-Za-z][A-Za-z\.\s]{2,20})\s+(\d{1,2})%\s+(\d{1,2})%(?:\s+(\d{1,2})%\s+(\d{1,2})%)?", lines)
            applied = 0
            for t_str, b1, m1, b2, m2 in hits:
                tk = t_str.strip().lower()
                for idx, gm in enumerate(games):
                    aw = gm.get("away", "").lower()
                    if tk in aw or (aw and aw.split()[-1] in tk):
                        gid = str(gm.get("id", idx))
                        manual[gid] = {
                            "sp_b": int(b1),
                            "sp_m": int(m1),
                            "tot_b": int(b2) if b2 else int(b1),
                            "tot_m": int(m2) if m2 else int(m1),
                            "ml_b": int(b1),
                            "ml_m": int(m1),
                        }
                        applied += 1
            save_manual(manual)
            st.success(f"Applied splits to {applied} game(s)!")
            st.rerun()

    shown = 0
    for idx, g in enumerate(games):
        lg = g.get("league", "")
        if lg not in LEAGUES:
            continue
        gid = str(g.get("id", idx))
        away_name = g.get("away", "Away")
        home_name = g.get("home", "Home")

        feed_map = pull_vsin_dk_cleatz_only(lg)
        matched = None
        for k, val in feed_map.items():
            if k in away_name.lower() or away_name.lower().split()[-1] in k:
                matched = val
                break

        if matched:
            src_label = matched["source"]
            sb_a, sm_val = matched["sp_b"], matched["sp_m"]
            tb_a, tm_val = matched["tot_b"], matched["tot_m"]
            mb_a, mm_val = matched["ml_b"], matched["ml_m"]
        else:
            src_label = "VSiN / DK / Cleatz (Awaiting / Manual)"
            sb_a, sm_val, tb_a, tm_val, mb_a, mm_val = 50, 50, 50, 50, 50, 50

        if gid in manual:
            saved_g = manual[gid]
            src_label = "MANUAL / PASTED"
            sb_a, sm_val = saved_g["sp_b"], saved_g["sp_m"]
            tb_a, tm_val = saved_g["tot_b"], saved_g["tot_m"]
            mb_a, mm_val = saved_g["ml_b"], saved_g["ml_m"]

        max_gap = max(abs(sb_a - sm_val), abs(tb_a - tm_val), abs(mb_a - mm_val))
        badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else f"{max_gap}% Gap"

        with st.expander(f"{lg} • {away_name} vs {home_name} — {badge} [{src_label}]"):
            for label, b_a, m_a in [
                ("Spread", sb_a, sm_val),
                ("Total (O/U)", tb_a, tm_val),
                ("Moneyline", mb_a, mm_val),
            ]:
                b_h, m_h = 100 - b_a, 100 - m_a
                gap = abs(b_a - m_a)
                tag = f"🔥 {gap}% GAP" if gap >= 15 else f"{gap}% Gap"
                st.markdown(f"""
                <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                    <div style="display:flex; justify-content:space-between;">
                        <span><b>{label} Tickets ({away_name}):</b> {b_a}% / {b_h}%</span>
                        <span><b>Money ($):</b> {m_a}% / {m_h}% ({tag})</span>
                    </div>
                    <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:3px;">
                        <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                        <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                    </div>
                </div>
                """, unsafe_allow_html=True)

            st.markdown(f"**✏️ Manual Entry ({away_name} / Over % — Home / Under auto-calculates):**")
            c1, c2 = st.columns(2)
            with c1:
                in_sp_b = st.number_input("Spread Tickets %", 0, 100, int(sb_a), key=f"v_spb_{gid}")
                in_tot_b = st.number_input("Over Tickets %", 0, 100, int(tb_a), key=f"v_totb_{gid}")
                in_ml_b = st.number_input("ML Tickets %", 0, 100, int(mb_a), key=f"v_mlb_{gid}")
            with c2:
                in_sp_m = st.number_input("Spread Money ($) %", 0, 100, int(sm_val), key=f"v_spm_{gid}")
                in_tot_m = st.number_input("Over Money ($) %", 0, 100, int(tm_val), key=f"v_totm_{gid}")
                in_ml_m = st.number_input("ML Money ($) %", 0, 100, int(mm_val), key=f"v_mlm_{gid}")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("💾 Save Splits", key=f"v_save_{gid}", use_container_width=True):
                    manual[gid] = {"sp_b": in_sp_b, "sp_m": in_sp_m, "tot_b": in_tot_b, "tot_m": in_tot_m, "ml_b": in_ml_b, "ml_m": in_ml_m}
                    save_manual(manual)
                    st.rerun()
            with b2:
                if st.button("🔄 Reset Auto", key=f"v_rst_{gid}", use_container_width=True):
                    manual.pop(gid, None)
                    save_manual(manual)
                    st.rerun()
        shown += 1

    if shown == 0:
        st.info("No team-sport games loaded yet—tap **⚡ Scan Now** above.")

def render_game_splits_drawer(g, idx=0):
    lg = g.get("league", "")
    if lg not in LEAGUES:
        return
    gid = str(g.get("id", idx))
    away_name = g.get("away", "Away")
    home_name = g.get("home", "Home")
    manual = load_manual()

    feed_map = pull_vsin_dk_cleatz_only(lg)
    matched = next((v for k, v in feed_map.items() if k in away_name.lower() or away_name.lower().split()[-1] in k), None)

    if matched:
        src_label = matched["source"]
        sb_a, sm_val, tb_a, tm_val, mb_a, mm_val = matched["sp_b"], matched["sp_m"], matched["tot_b"], matched["tot_m"], matched["ml_b"], matched["ml_m"]
    else:
        src_label = "VSiN / DK / Cleatz"
        sb_a, sm_val, tb_a, tm_val, mb_a, mm_val = 50, 50, 50, 50, 50, 50

    if gid in manual:
        sv = manual[gid]
        src_label = "MANUAL"
        sb_a, sm_val, tb_a, tm_val, mb_a, mm_val = sv["sp_b"], sv["sp_m"], sv["tot_b"], sv["tot_m"], sv["ml_b"], sv["ml_m"]

    max_gap = max(abs(sb_a - sm_val), abs(tb_a - tm_val), abs(mb_a - mm_val))
    badge = f"🔥 {max_gap}% SHARP GAP" if max_gap >= 15 else f"{max_gap}% Gap"

    with st.expander(f"📊 {away_name} vs {home_name} — Tickets % vs. Money ($) % • {badge} [{src_label}]"):
        for label, b_a, m_a in [("Spread", sb_a, sm_val), ("Total (O/U)", tb_a, tm_val), ("Moneyline", mb_a, mm_val)]:
            b_h, m_h = 100 - b_a, 100 - m_a
            gap = abs(b_a - m_a)
            tag = f"🔥 {gap}% GAP" if gap >= 15 else f"{gap}% Gap"
            st.markdown(f"""
            <div style="margin:6px 0 10px 0; font-size:0.84rem;">
                <div style="display:flex; justify-content:space-between;">
                    <span><b>{label} Tickets ({away_name}):</b> {b_a}% / {b_h}%</span>
                    <span><b>Money ($):</b> {m_a}% / {m_h}% ({tag})</span>
                </div>
                <div style="width:100%; height:10px; background:#1E293B; border-radius:99px; overflow:hidden; display:flex; margin-top:3px;">
                    <div style="background:#38BDF8; height:100%; width:{m_a}%"></div>
                    <div style="background:#818CF8; height:100%; width:{m_h}%"></div>
                </div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown(f"**✏️ Manual Entry ({away_name} / Over % — Home / Under auto-calculates):**")
        c1, c2 = st.columns(2)
        with c1:
            in_sp_b = st.number_input("Spread Tickets %", 0, 100, int(sb_a), key=f"g_spb_{gid}_{idx}")
            in_tot_b = st.number_input("Over Tickets %", 0, 100, int(tb_a), key=f"g_totb_{gid}_{idx}")
            in_ml_b = st.number_input("ML Tickets %", 0, 100, int(mb_a), key=f"g_mlb_{gid}_{idx}")
        with c2:
            in_sp_m = st.number_input("Spread Money ($) %", 0, 100, int(sm_val), key=f"g_spm_{gid}_{idx}")
            in_tot_m = st.number_input("Over Money ($) %", 0, 100, int(tm_val), key=f"g_totm_{gid}_{idx}")
            in_ml_m = st.number_input("ML Money ($) %", 0, 100, int(mm_val), key=f"g_mlm_{gid}_{idx}")

        b1, b2 = st.columns(2)
        with b1:
            if st.button("💾 Save Splits", key=f"g_save_{gid}_{idx}", use_container_width=True):
                manual[gid] = {"sp_b": in_sp_b, "sp_m": in_sp_m, "tot_b": in_tot_b, "tot_m": in_tot_m, "ml_b": in_ml_b, "ml_m": in_ml_m}
                save_manual(manual)
                st.rerun()
        with b2:
            if st.button("🔄 Reset Auto", key=f"g_rst_{gid}_{idx}", use_container_width=True):
                manual.pop(gid, None)
                save_manual(manual)
                st.rerun()

