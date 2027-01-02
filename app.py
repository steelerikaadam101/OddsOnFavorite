import streamlit as st
st.set_page_config(page_title="OddsOnFavorite",page_icon="🔥",layout="wide")
import json,os,sqlite3
from datetime import datetime
import pandas as pd,streamlit as st
from database import TEST_MODE,get_connection,init_db
from splits_parser import parse_draftkings_bulk,parse_cleatz_bulk,save_parsed_splits
from parlay_builder import build_parlay_combinations,save_generated_parlays
from scanner import run_wave_scan
from boxscore_sync import run_overnight_sync_and_backup
from diagnostics import run_sport_diagnostics,approve_diagnostic_proposal
init_db()
st.markdown("<style>.stApp{background:#0D1117;color:#F0F6FC}h1,h2,h3{color:#FF5500!important}.metric-card{background:#161B22;border:1px solid #30363D;border-left:4px solid #FF5500;border-radius:8px;padding:14px;margin-bottom:10px}.edge-badge{background:rgba(255,85,0,.18);color:#FF7B33;border:1px solid #FF5500;padding:2px 8px;border-radius:12px;font-size:.8rem;font-weight:700}.stButton>button{background:#FF5500;color:#FFF;border:none;font-weight:700}</style>",unsafe_allow_html=True)
PIN=os.getenv("ADMIN_PIN","2468")
st.session_state.setdefault("is_admin",False)
with st.sidebar:
 st.markdown("## 🔥 OddsOnFavorite")
 if not st.session_state.is_admin:
  st.info("👀 Read-Only Mode")
  p=st.text_input("Admin PIN",type="password")
  if st.button("Unlock") and p==PIN: st.session_state.is_admin=True; st.rerun()
 else:
  st.success("🔓 Admin Active")
  if st.button("Lock"): st.session_state.is_admin=False; st.rerun()
 selected_sport=st.selectbox("Sport",["ALL","NFL","CFB","NBA","CBB","NHL","MLB","MMA","TENNIS","GOLF"])
 min_ev=st.slider("Min EV %",-5.0,20.0,0.0,0.5)
 min_conf=st.slider("Min Conf",0,100,0,5)
def _fmt_pick(r):
 s=str(r.get('top_side') or 'PASS')
 ln=r.get('top_line')
 ltxt=f" {ln:g}" if pd.notna(ln) else ""
 if s.upper()=="HOME": return f"{r['home_team']}{ltxt}"
 if s.upper()=="AWAY": return f"{r['away_team']}{ltxt}"
 return f"{s}{ltxt}"
conn=get_connection()
if TEST_MODE and pd.read_sql_query("SELECT 1 FROM games WHERE game_date='2026-12-25'",conn).empty:
 run_wave_scan("MORNING",game_date="2026-12-25")
dates_df=pd.read_sql_query("SELECT DISTINCT game_date FROM games ORDER BY game_date DESC",conn)
avail=dates_df["game_date"].tolist() if not dates_df.empty else [datetime.utcnow().strftime("%Y-%m-%d")]
_today_cst = __import__("datetime").datetime.now(__import__("zoneinfo").ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
selected_date=st.sidebar.selectbox("Slate Date",avail,index=avail.index(_today_cst) if _today_cst in avail else 0)
q="SELECT * FROM games WHERE game_date=?"
par=[selected_date]
if selected_sport!="ALL": q+=" AND sport=?"; par.append(selected_sport)
df=pd.read_sql_query(q,conn,params=par)
if not df.empty and "start_time_utc" in df.columns:
    _now_utc = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    def _is_upcoming(ct_val):
        if not ct_val:
            return True
        try:
            return __import__("datetime").datetime.fromisoformat(str(ct_val).replace("Z", "+00:00")) > _now_utc
        except Exception:
            return True
    df = df[df["start_time_utc"].apply(_is_upcoming)].reset_index(drop=True)
def _fmt_cst(ct_val):
    if not ct_val:
        return "TBD"
    try:
        dt_cst = __import__("datetime").datetime.fromisoformat(str(ct_val).replace("Z", "+00:00")).astimezone(__import__("zoneinfo").ZoneInfo("America/Chicago"))
        return dt_cst.strftime("%I:%M %p CST").lstrip("0")
    except Exception:
        return "TBD"
if not df.empty and "start_time_utc" in df.columns:
    df["tip_cst"] = df["start_time_utc"].apply(_fmt_cst)
elif not df.empty:
    df["tip_cst"] = "TBD"
st.title("🔥 OddsOnFavorite — 9-Sport Sharp Analytics")
for c in ["ev_pct","confidence_score","kelly_units","true_prob"]:
 if not df.empty: df[c]=pd.to_numeric(df[c],errors="coerce").fillna(0.0)
filt=df[(df["ev_pct"]>=min_ev)&(df["confidence_score"]>=min_conf)].sort_values(["ev_pct","confidence_score"],ascending=False) if not df.empty else pd.DataFrame()
c1,c2,c3,c4=st.columns(4)
c1.metric("Slate Games",len(df))
c2.metric("Actionable Edges",len(filt[filt["ev_pct"]>0]) if not filt.empty else 0)
c3.metric("Top EV %",f"{filt['ev_pct'].max():.2f}%" if not filt.empty else "0.00%")
c4.metric("Total Kelly",f"{filt[filt['ev_pct']>0]['kelly_units'].sum():.2f}u" if not filt.empty else "0.00u")
tabs=["📊 Top Edges & Slate","🔥 Player Props","🎯 Correlation Parlays"]+(["📋 Splits Parser","🛠️ Admin & Diagnostics"] if st.session_state.is_admin else [])
t=st.tabs(tabs)
def _src_style(v):
    s_up=str(v).upper()
    if "CLEATZ" in s_up: return "background-color: rgba(30, 144, 255, 0.22); color: #38BDF8; font-weight: bold;"
    if "DRAFTKINGS" in s_up: return "background-color: rgba(255, 85, 0, 0.22); color: #FF6B1A; font-weight: bold;"
    return ""
with t[0]:
 if filt.empty: st.warning("No games match filters.")
 else:
  for _,r in filt.iterrows():
   drv=json.loads(r.get("drivers_json") or "[]") if isinstance(r.get("drivers_json"),str) else []
   st.markdown(f"<div class='metric-card'><b>[{r['sport']}] {r['away_team']} @ {r['home_team']}</b> <span style='color:#93c5fd;'>• {r.get('tip_cst', 'TBD')}</span> — EV: <b style='color:#FF5500'>{r['ev_pct']:+.2f}%</b> | Kelly: <b>{r['kelly_units']:.2f}u</b><br>Pick: <b>{_fmt_pick(r)} ({int(r['top_odds']) if pd.notna(r.get('top_odds')) else 0:+d})</b> • Prob: <b>{r.get('true_prob',0)*100:.1f}%</b> • Conf: <b>{r['confidence_score']:.0f}/100</b><br><small>Drivers: {' • '.join(str(x) for x in drv[:4])}</small></div>",unsafe_allow_html=True)
   _v_label, _v_neut = __import__("venues").resolve_venue_and_neutral(r.get("sport",""), r.get("home_team",""), r.get("away_team",""), r.get("game_date",""))
   with st.expander(f"🔍 Matchup Hub: {r['away_team']} @ {r['home_team']} ({r.get('tip_cst', 'TBD')}) — 📍 {_v_label}"):
       st.caption(f"🏟️ **Venue:** {_v_label} | {'⚖️ Neutral Site (0.0 HFA)' if _v_neut else '🏠 Home Field Active'}")
       eid,sp,aw,hm=r.get("event_id",""),r.get("sport",""),r.get("away_team",""),r.get("home_team","")
       c1,c2=st.columns(2)
       with c1:
           st.markdown("**📊 All Model Drivers & Context**")
           for d_item in drv: st.write(f"• {d_item}")
           for lbl,col in [("Weather","weather_json"),("Starters","starter_info_json"),("Period Splits","period_splits_json")]:
               val=r.get(col)
               if val and str(val) not in ("","{}","[]","None"): st.caption(f"{lbl}: {val}")
           if r.get("full_pricing_json"):
               try:
                   pr=json.loads(r["full_pricing_json"]) if isinstance(r["full_pricing_json"],str) else r["full_pricing_json"]
                   if pr:
                     _ml_h = r.get("pregame_ml_home") or r.get("afternoon_ml_home") or r.get("morning_ml_home")
                     _ml_a = r.get("pregame_ml_away") or r.get("afternoon_ml_away") or r.get("morning_ml_away")
                     for _row in pr:
                       _lbl = str(_row.get("label", ""))
                       if ("ML" in _lbl or str(_row.get("market", "")).lower() in ("h2h", "ml")) and _row.get("odds") == -110:
                         _real_ml = _ml_h if (hm and hm in _lbl) else (_ml_a if (aw and aw in _lbl) else None)
                         if _real_ml is not None:
                           _row["odds"] = int(_real_ml)
                     st.markdown("**All Markets Pricing**"); st.dataframe(pd.DataFrame(pr)[["label","odds","true_prob_pct","ev_pct","kelly_units","confidence_score"]],use_container_width=True,hide_index=True)
               except Exception: pass
       with c2:
           st.markdown("**📈 Wave Line Movement & Sharp Splits**")
           waves=[{"Wave":w.upper(),"Home Sprd":r.get(f"{w}_spread_home"),"Total":r.get(f"{w}_total"),"ML H/A":f"{r.get(f'{w}_ml_home')}/{r.get(f'{w}_ml_away')}","Sharp ML H/A":f"{r.get(f'{w}_sharp_ml_home')}/{r.get(f'{w}_sharp_ml_away')}","Hold %":r.get(f"{w}_hold_pct")} for w in ["morning","afternoon","pregame"] if any(pd.notna(r.get(f"{w}_{k}")) for k in ["spread_home","total","ml_home","sharp_ml_home","hold_pct"])]
           if waves:
               st.dataframe(pd.DataFrame(waves),use_container_width=True,hide_index=True)
           else:
               st.caption("No multi-wave line snapshots recorded yet.")
       st.markdown("**🎯 Sharp Money Gap Splits (DraftKings & Cleatz)**")
       try:
           _norm_eid = __import__("team_mapper").make_event_id(sp, r.get("game_date",""), aw, hm)
           _pair_pat = f"%::{__import__("team_mapper").normalize_entity(sp, aw)}@{__import__("team_mapper").normalize_entity(sp, hm)}"
           gap_df=pd.read_sql_query("SELECT source AS Source,market AS Market,side AS Side,money_pct AS [Handle %],ticket_pct AS [Bets %],gap_pct AS [Gap %],COALESCE(CAST(odds AS TEXT),'Pending API') AS Odds,result,net_units,graded FROM gap_performance WHERE event_id IN (?, ?) OR (UPPER(sport)=UPPER(?) AND LOWER(event_id) LIKE LOWER(?)) ORDER BY ABS(gap_pct) DESC",conn,params=(eid, _norm_eid, sp, _pair_pat))
           if not gap_df.empty:
               gap_df["Status"]=gap_df.apply(lambda x: f"{x['result']} ({x['net_units']:+.2f}u)" if x["graded"]==1 else "Pending",axis=1)
               st.dataframe(gap_df.drop(columns=["result","net_units","graded"]).style.map(_src_style,subset=["Source"]),use_container_width=True,hide_index=True)
           else:
               st.caption("No DraftKings or Cleatz gap splits parsed for this game yet (paste splits in Splits Parser tab).")
       except Exception as ex: st.caption(f"Gap splits unavailable: {ex}")
       st.markdown("**⏱️ All Quarters & Periods Breakdown (1Q–4Q / 1H–2H / P1–P3)**")
       try:
           import re as _re
           ps_raw=json.loads(r.get("period_splits_json") or "{}") if isinstance(r.get("period_splits_json"),str) else (r.get("period_splits_json") or {})
           pm_m=_re.search(r"Projection:\s*([A-Za-z0-9 .\x27-]+?)\s*([+-]?\d+(?:\.\d+)?)"," ".join(str(x) for x in drv))
           pt_m=_re.search(r"Total\s*(\d+(?:\.\d+)?)"," ".join(str(x) for x in drv))
           f_team=pm_m.group(1).strip() if pm_m else hm; f_sprd=float(pm_m.group(2)) if pm_m else 0.0; f_tot=float(pt_m.group(1)) if pt_m else 0.0
           base_prob=float(r.get("true_prob",0.52) or 0.52); base_conf=float(r.get("confidence_score",65) or 65)
           segs=[("1P",0.31,0.96),("2P",0.35,1.02),("3P",0.34,1.00)] if sp=="NHL" else ([("F5 (1-5 Inn)",0.55,1.03),("Full Game",1.00,1.00)] if sp=="MLB" else [("1Q",0.24,1.04),("2Q",0.26,0.98),("3Q",0.25,1.02),("4Q",0.25,0.96),("1H",0.50,1.02),("2H",0.50,0.99)])
           prows=[]
           for seg,wt,mult in segs:
               sm=round(f_sprd*wt,1); stot=round(f_tot*wt,1); spb=min(0.78,max(0.50,round(0.50+(base_prob-0.50)*mult,3))); scf=min(99,int(round(base_conf*mult)))
               lean=f"{f_team} {sm:+.1f}" if f_sprd!=0 else "Even"; note=ps_raw.get(seg.lower(),ps_raw.get(seg,"Model Split"))
               prows.append({"Period":seg,"Proj Line":lean,"Proj Total":stot if f_tot>0 else "-","Win Prob %":f"{spb*100:.1f}%","Conf":f"{scf}/100","Split Source":str(note)})
           best_p=max(prows,key=lambda x:float(x["Win Prob %"].rstrip("%")))
           st.caption(f"⭐ Top Period Lean: **{best_p['Period']} — {best_p['Proj Line']}** ({best_p['Win Prob %']} Prob | Conf {best_p['Conf']})")
           st.dataframe(pd.DataFrame(prows),use_container_width=True,hide_index=True)
       except Exception as ex: st.caption(f"Period breakdown unavailable: {ex}")
       st.markdown("**🏟️ Team Profiles & L3 / L5 / L10 Form**")
       try:
           tdf_all=pd.read_sql_query("SELECT team_name,overall_record,ats_record,ou_record,home_record,road_record,rolling_stats_json FROM team_profiles WHERE sport=?",conn,params=(sp,))
           def _tkey(s):
             import unicodedata
             from team_mapper import normalize_entity
             s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()
             for a, b in [(" st ", " state "), (" st.", " state"), ("se ", "southeast "), ("sw ", "southwest "), ("nw ", "northwest "), ("ne ", "northeast "), ("csu ", "cal state "), ("cal baptist", "california baptist")]:
               s = s.replace(a, b)
             return normalize_entity(sp, s)
           _wanted = {_tkey(aw): aw, _tkey(hm): hm}
           if not tdf_all.empty:
             tdf_all["_k"] = tdf_all["team_name"].apply(_tkey)
             tdf = tdf_all[tdf_all["_k"].isin(_wanted.keys())].copy()
             tdf["team_name"] = tdf["_k"].map(_wanted)
           else:
             tdf = tdf_all
           g_hist=pd.read_sql_query("SELECT home_team,away_team,home_score,away_score,pregame_spread_home,pregame_total FROM games WHERE sport=? AND status='final' AND (home_team IN (?,?) OR away_team IN (?,?)) ORDER BY game_date DESC LIMIT 30",conn,params=(sp,aw,hm,aw,hm))
           l_rows=[]
           for tm in [aw,hm]:
               t_g=g_hist[(g_hist["home_team"]==tm)|(g_hist["away_team"]==tm)] if not g_hist.empty else pd.DataFrame()
               def _win_sum(sub):
                   if sub.empty: return "Pending (Sync)"
                   w=sum(1 for _,x in sub.iterrows() if (x["home_team"]==tm and x["home_score"]>x["away_score"]) or (x["away_team"]==tm and x["away_score"]>x["home_score"]))
                   pts=sum((x["home_score"] if x["home_team"]==tm else x["away_score"]) for _,x in sub.iterrows())/len(sub)
                   return f"{w}-{len(sub)-w} ({pts:.1f} ppg)"
               tp_row=tdf[tdf["team_name"]==tm].iloc[0] if (not tdf.empty and not tdf[tdf["team_name"]==tm].empty) else None
               rs=json.loads(tp_row["rolling_stats_json"]) if (tp_row is not None and tp_row.get("rolling_stats_json")) else {}
               l_rows.append({"Team":tm,"Record":tp_row["overall_record"] if tp_row is not None else "-","ATS":tp_row["ats_record"] if tp_row is not None else "-","O/U":tp_row["ou_record"] if tp_row is not None else "-","L3 Form":rs.get("L3",_win_sum(t_g.head(3))),"L5 Form":rs.get("L5",_win_sum(t_g.head(5))),"L10 Form":rs.get("L10",_win_sum(t_g.head(10)))})
           st.dataframe(pd.DataFrame(l_rows),use_container_width=True,hide_index=True)
       except Exception as ex: st.caption(f"Team profiles unavailable: {ex}")
       st.markdown("**🔥 Game Player Props & Recent Logs**")
       try:
           gprops=pd.read_sql_query("SELECT player_name,team_name,market,pregame_line,recommended_side,proj_stat,ev_pct,kelly_units,confidence_score,period_avgs_json FROM player_profiles WHERE event_id=? ORDER BY ev_pct DESC",conn,params=(eid,))
           if not gprops.empty:
               st.dataframe(gprops,use_container_width=True,hide_index=True)
           else:
               st.caption("No player props scanned for this game yet.")
           glogs=pd.read_sql_query("SELECT game_date,player_name,team_name,minutes_or_toip,stats_json FROM player_game_logs WHERE sport=? AND team_name IN (?,?) ORDER BY game_date DESC LIMIT 15",conn,params=(sp,aw,hm))
           if not glogs.empty: st.caption("Recent Player Game Logs (L3/L5/L10 Boxscores):"); st.dataframe(glogs,use_container_width=True,hide_index=True)
       except Exception as ex: st.caption(f"Props/logs unavailable: {ex}")
with t[1]:
 pq="SELECT * FROM player_props WHERE game_date=?"+(" AND sport=?" if selected_sport!="ALL" else "")
 try:
  pdf=pd.read_sql_query(pq,conn,params=par)
 except Exception:
  pdf=pd.DataFrame()
 if pdf.empty: st.info("No player props on this slate yet.")
 else:
  for _,pr in pdf.sort_values("ev_pct",ascending=False).iterrows():
   st.markdown(f"<div class='metric-card'><b>[{pr.get('sport','')}] {pr.get('player_name','Player')}</b> — {pr.get('prop_type','')} {pr.get('side','')} {pr.get('line','')} ({int(pr.get('odds',-110)):+d}) | EV: <b style='color:#FF5500'>{float(pr.get('ev_pct',0)):+.2f}%</b> | Kelly: <b>{float(pr.get('kelly_units',0)):.2f}u</b></div>",unsafe_allow_html=True)
with t[2]:
 cands=[{"event_id":r["event_id"],"sport":r["sport"],"matchup":f"{r['away_team']} @ {r['home_team']}","market":r.get("top_market") or "ML","side":r.get("top_side") or r["home_team"],"line":r.get("top_line"),"odds":int(r["top_odds"]) if pd.notna(r.get("top_odds")) else -110,"true_prob":float(r["true_prob"]),"ev_pct":float(r["ev_pct"]),"confidence_score":float(r["confidence_score"])} for _,r in filt[filt["ev_pct"]>0].iterrows()] if not filt.empty else []
 legs=st.multiselect("Leg Counts",[2,3,4],default=[2,3])
 if len(cands)>=2 and legs:
  for i,p in enumerate(build_parlay_combinations(cands,leg_counts=legs,top_n=10),1):
   st.markdown(f"<div class='metric-card'><b>#{i} ({len(p.get('legs',[]))}-Leg)</b> — Odds: <b>{int(p.get('parlay_odds',0)):+d}</b> | EV: <b style='color:#FF5500'>{p.get('ev_pct',0):+.2f}%</b> | Kelly: <b>{p.get('kelly_units',0):.2f}u</b><br><small>{" + ".join([f"[{l.get('sport')}] {l.get('matchup', '')} — {l.get('side', '')} {l.get('line', '') or ''} ({int(l.get('odds',-110)):+d})" for l in p.get('legs',[])])}</small></div>",unsafe_allow_html=True)
if len(t) > 3:
 with t[3]:
     if st.session_state.is_admin:
         sp_sport=st.selectbox("Splits Sport",["NBA","NFL","CFB","CBB","NHL","MLB"],key="sp_sport")
         sc1,sc2=st.columns(2)
         with sc1:
             dk_txt=st.text_area("Paste DraftKings splits text",height=220,key="dk_box")
         with sc2:
             cl_txt=st.text_area("Paste Cleatz splits text",height=220,key="cl_box")
         if st.button("Parse & Save Splits",type="primary",key="btn_save_splits"):
             tot_p=0; tot_s=0
             if dk_txt.strip():
                 p1=parse_draftkings_bulk(dk_txt,sp_sport,datetime.now().strftime("%Y-%m-%d"))
                 r1=save_parsed_splits(p1); tot_p+=len(p1); tot_s+=r1.get("saved",0) if isinstance(r1,dict) else 0
             if cl_txt.strip():
                 p2=parse_cleatz_bulk(cl_txt,sp_sport,datetime.now().strftime("%Y-%m-%d"))
                 r2=save_parsed_splits(p2); tot_p+=len(p2); tot_s+=r2.get("saved",0) if isinstance(r2,dict) else 0
             st.success(f"Parsed {tot_p} games -> Saved: {tot_s} (DraftKings + Cleatz)")
         st.markdown("**🏆 DraftKings vs. Cleatz Leaderboard (Spread • Total • Moneyline)**")
         try:
             h2h=pd.read_sql_query("SELECT source AS Source,market AS Market,COUNT(*) AS Graded,SUM(CASE WHEN result='WIN' THEN 1 ELSE 0 END) AS Wins,SUM(CASE WHEN result='LOSS' THEN 1 ELSE 0 END) AS Losses,ROUND(100.0*SUM(CASE WHEN result='WIN' THEN 1 ELSE 0 END)/MAX(1,COUNT(*)),1) AS [Win %],ROUND(SUM(COALESCE(net_units,0)),2) AS [Net Units],ROUND(AVG(ABS(gap_pct)),1) AS [Avg Gap %] FROM gap_performance WHERE graded=1 GROUP BY source,market ORDER BY market, [Net Units] DESC",conn)
             if not h2h.empty:
                 st.dataframe(h2h.style.map(_src_style,subset=["Source"]),use_container_width=True,hide_index=True)
             else:
                 st.caption("No graded DraftKings vs. Cleatz plays yet — overnight Boxscore Sync will populate Win %, Net Units, and Spread/Total/ML comparison automatically.")
         except Exception as ex: st.caption(f"Leaderboard unavailable: {ex}")
     st.markdown("**🎯 Saved Sharp Money Gap Splits (DraftKings & Cleatz)**")
     if st.button("Clear All Splits", key="clear_all_splits_btn"):
         conn.execute("DELETE FROM gap_performance")
         conn.commit()
         st.rerun()
     try:
         all_gaps=pd.read_sql_query("SELECT game_date AS Date,event_id AS Matchup,market AS Market,side AS Side,source AS Source,money_pct AS [Handle %],ticket_pct AS [Bets %],gap_pct AS [Gap %],COALESCE(CAST(odds AS TEXT),'Pending API') AS Odds FROM gap_performance ORDER BY game_date DESC,event_id,market,side,source LIMIT 60",conn)
         if not all_gaps.empty:
             st.dataframe(all_gaps.style.map(_src_style,subset=["Source"]),use_container_width=True,hide_index=True)
         else:
             st.caption("No gap splits saved yet — paste DraftKings on the left and Cleatz on the right, then click Parse & Save Splits.")
     except Exception as ex: st.caption(f"Gap table error: {ex}")
 if st.session_state.is_admin and len(t) > 4:
     with t[4]:
      b1,b2,b3,b4=st.columns(4)
      if b1.button("MORNING"): st.json(run_wave_scan("MORNING",game_date=selected_date))
      if b2.button("AFTERNOON"): st.json(run_wave_scan("AFTERNOON",game_date=selected_date))
      if b3.button("PREGAME"): st.json(run_wave_scan("PREGAME",game_date=selected_date))
      if b4.button("Boxscore Sync"): st.json(run_overnight_sync_and_backup())
      ds=st.selectbox("Diag Scope",["ALL","NFL","CFB","NBA","CBB","NHL","MLB","MMA","TENNIS","GOLF"])
      if st.button("Run Diagnostics"): st.json(run_sport_diagnostics(sport=ds,force=True))
      ddf=pd.read_sql_query("SELECT * FROM diagnostics_log ORDER BY diag_id DESC LIMIT 10",conn)
      if not ddf.empty: st.dataframe(ddf,use_container_width=True)
      if not ddf.empty:
       for _,dr in ddf[ddf["approval_status"]=="PENDING"].iterrows():
        did=int(dr["diag_id"])
        ca,cb=st.columns(2)
        if ca.button(f"Approve #{did}",key=f"a{did}"): st.json(approve_diagnostic_proposal(did,True)); st.rerun()
        if cb.button(f"Reject #{did}",key=f"r{did}"): st.json(approve_diagnostic_proposal(did,False)); st.rerun()
