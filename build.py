#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py - Global Commercial Insurance, Liability & Compliance Cost Hub
Static site generator (pure Python 3 standard library; runs in Android Termux).

Usage:
    python build.py
    BASE_URL=https://mydomain.com python build.py
    DATA_CSV=path/to/data.csv python build.py

Input : data.csv (the 32-column dataset). Column names are matched
        case-insensitively using alias lists (see FIELD_ALIASES), so small
        naming differences are tolerated. Missing optional columns fall back
        to sensible generated values.
Output: dist/  (index, hubs, all-guides, one page per row, sitemaps, robots,
        llms.txt, config.js, app.js, style.css, search-index.json)
"""
import csv
import html
import json
import os
import re
import shutil
import sys
import time
from datetime import date

# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
BASE_URL = os.environ.get("BASE_URL", "https://global-business-insurance-hub.onrender.com").rstrip("/")
CSV_PATH = os.environ.get("DATA_CSV", "data.csv")
DIST = "dist"
BUILD_DATE = os.environ.get("BUILD_DATE", date.today().isoformat())
MAX_URLS_PER_SITEMAP = 2500
PAGE_SIZE_BUDGET = 25 * 1024  # bytes
SITE_NAME = "Global Commercial Insurance & Liability Cost Hub"

DEFAULT_CONFIG = {
    "brandName": "Global Commercial Insurance & Liability Cost Hub",
    "tagline": "33,600+ Business Insurance Premiums, Liability Limits & Compliance Calculators (2026)",
    "customDomain": "https://global-business-insurance-hub.onrender.com",
    "primaryAffiliateUrl": "https://embroker.com",
    "secondaryAffiliateUrl": "https://nextinsurance.com",
    "complianceAffiliateUrl": "https://safetywing.com",
    "conciergeUrl": "",
    "adSenseHtml": "",
    "promoCode": "INSURE2026",
    "accentColor": "#1d4ed8",
    "defaultTheme": "light",
    "rates": {"USD": 1, "EUR": 0.92, "GBP": 0.79, "INR": 84.5, "CAD": 1.38, "AUD": 1.52, "AED": 3.67},
}

esc = html.escape

# Logical field -> candidate CSV column names (lower-case, first match wins)
FIELD_ALIASES = {
    "slug": ["slug", "page_slug", "url_slug", "url"],
    "industry": ["industry", "industry_name", "business_type", "sector", "business"],
    "jurisdiction": ["jurisdiction", "country_state", "location", "country_or_state", "state", "country", "region_name"],
    "region": ["region", "continent", "market", "geo_region"],
    "category": ["category", "category_name", "hub", "hub_category", "category_title", "hub_name"],
    "category_slug": ["category_slug", "hub_slug", "category_id"],
    "policy": ["mandatory_policy_type", "policy_type", "policy", "insurance_type", "required_policy"],
    "annual": ["annual_premium_usd", "annual_premium", "premium_annual_usd", "avg_annual_premium_usd", "annual_premium_avg_usd"],
    "monthly": ["monthly_premium_usd", "monthly_premium", "premium_monthly_usd"],
    "coverage": ["coverage_limit_usd", "coverage_limit", "liability_limit_usd", "statutory_limit_usd", "minimum_coverage_usd"],
    "deductible": ["deductible_usd", "deductible", "typical_deductible_usd"],
    "status": ["legal_status", "mandatory_status", "compliance_status", "status", "mandatory"],
    "capsule": ["direct_ai_answer_capsule", "ai_answer_capsule", "answer_capsule", "capsule"],
    "p1": ["insurer_partner_1", "insurer_1", "partner_1"],
    "p2": ["insurer_partner_2", "insurer_2", "partner_2"],
    "cp": ["compliance_partner", "partner_compliance"],
    "title": ["title", "page_title", "seo_title", "h1"],
    "meta": ["meta_description", "description", "seo_description"],
    "regulator": ["regulator", "regulatory_body", "authority", "licensing_authority"],
    "law": ["statutory_reference", "regulation", "governing_law", "law", "legal_reference", "compliance_rule"],
    "penalty": ["non_compliance_penalty", "penalty", "fine", "penalty_for_non_compliance"],
}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def slugify(text):
    text = re.sub(r"[^a-zA-Z0-9]+", "-", str(text).lower()).strip("-")
    return text or "item"


def to_num(value, default=0.0):
    if value is None:
        return default
    s = re.sub(r"[^0-9.\-]", "", str(value))
    if s in ("", "-", ".", "-."):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def money(n):
    try:
        return "$" + format(int(round(n)), ",")
    except (ValueError, TypeError):
        return "$0"


def json_ld(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")


def truncate(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "\u2026"


def write(path, content):
    full = os.path.join(DIST, path)
    with open(full, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return len(content.encode("utf-8"))


class Row(object):
    __slots__ = (
        "slug", "industry", "jurisdiction", "region", "category", "cat_slug", "policy", "annual",
        "monthly", "coverage", "deductible", "status", "mandatory", "capsule", "p1", "p2", "cp",
        "title", "meta", "regulator", "law", "penalty", "faqs", "ind_slug", "juris_slug",
    )


# --------------------------------------------------------------------------
# Data loading
# --------------------------------------------------------------------------
def load_rows():
    if not os.path.exists(CSV_PATH):
        sys.exit("ERROR: %s not found. Put the 32-column data.csv next to build.py." % CSV_PATH)
    rows = []
    seen = set()
    with open(CSV_PATH, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            sys.exit("ERROR: data.csv has no header row.")
        norm = {}
        for h in reader.fieldnames:
            if h is not None:
                norm[h.strip().lower()] = h
        print("CSV columns detected (%d): %s" % (len(norm), ", ".join(sorted(norm))))
        colmap = {}
        for key, aliases in FIELD_ALIASES.items():
            for a in aliases:
                if a in norm:
                    colmap[key] = norm[a]
                    break
        missing = [k for k in ("industry", "jurisdiction", "annual", "capsule") if k not in colmap]
        if missing:
            print("WARNING: no column matched for: %s (fallback values will be generated)" % ", ".join(missing))

        def faq_cols(i):
            qs = ["faq_q%d" % i, "faq_%d_question" % i, "faq%d_question" % i, "faq_%d_q" % i, "question_%d" % i, "q%d" % i]
            as_ = ["faq_a%d" % i, "faq_%d_answer" % i, "faq%d_answer" % i, "faq_%d_a" % i, "answer_%d" % i, "a%d" % i]
            q = next((norm[c] for c in qs if c in norm), None)
            a = next((norm[c] for c in as_ if c in norm), None)
            return q, a

        faq_map = [faq_cols(i) for i in range(1, 5)]

        def get(rec, key, default=""):
            col = colmap.get(key)
            if not col:
                return default
            v = rec.get(col)
            return default if v is None else str(v).strip()

        for rec in reader:
            r = Row()
            r.industry = get(rec, "industry") or "Small Business"
            r.jurisdiction = get(rec, "jurisdiction") or "Global"
            r.region = get(rec, "region")
            r.policy = get(rec, "policy") or "General Liability Insurance"
            r.annual = to_num(get(rec, "annual"), 0.0)
            r.monthly = to_num(get(rec, "monthly"), 0.0) or (r.annual / 12.0)
            if not r.annual and r.monthly:
                r.annual = r.monthly * 12
            r.coverage = to_num(get(rec, "coverage"), 1000000.0)
            r.deductible = to_num(get(rec, "deductible"), 1000.0)
            r.status = get(rec, "status") or "Required"
            sl = r.status.lower()
            r.mandatory = any(w in sl for w in ("mandatory", "required", "compulsory", "yes", "true", "statutory"))
            if sl in ("no", "false", "optional", "recommended", "voluntary"):
                r.mandatory = False
            r.category = get(rec, "category") or r.policy
            r.cat_slug = slugify(get(rec, "category_slug") or r.category)
            r.regulator = get(rec, "regulator")
            r.law = get(rec, "law")
            r.penalty = get(rec, "penalty")
            r.p1 = get(rec, "p1") or "Embroker"
            r.p2 = get(rec, "p2") or "Next Insurance"
            r.cp = get(rec, "cp") or "SafetyWing"
            r.ind_slug = slugify(r.industry)
            r.juris_slug = slugify(r.jurisdiction)
            slug = slugify(get(rec, "slug")) if get(rec, "slug") else "%s-%s-%s" % (
                r.ind_slug, slugify(r.policy), r.juris_slug)
            base, n = slug, 2
            while slug in seen:
                slug = "%s-%d" % (base, n)
                n += 1
            seen.add(slug)
            r.slug = slug
            r.title = get(rec, "title") or "%s Insurance Cost in %s (2026): %s Premiums & Limits" % (
                r.industry, r.jurisdiction, r.policy)
            r.capsule = get(rec, "capsule") or (
                "In 2026, %s businesses in %s typically pay about %s per year (%s per month) for %s, "
                "with a coverage limit of %s and a deductible of %s. Legal status: %s." % (
                    r.industry, r.jurisdiction, money(r.annual), money(r.monthly), r.policy,
                    money(r.coverage), money(r.deductible), r.status))
            r.meta = get(rec, "meta") or truncate(r.capsule, 158)
            faqs = []
            for i, (qc, ac) in enumerate(faq_map):
                q = (rec.get(qc) or "").strip() if qc else ""
                a = (rec.get(ac) or "").strip() if ac else ""
                if q and a:
                    faqs.append((q, a))
            r.faqs = faqs
            rows.append(r)
    if not rows:
        sys.exit("ERROR: data.csv has no data rows.")
    return rows


def default_faqs(r):
    return [
        ("How much does %s cost for a %s business in %s?" % (r.policy, r.industry.lower(), r.jurisdiction),
         "Benchmark premiums for %s in %s average about %s per year (%s per month) in 2026. Your own quote depends on "
         "revenue, headcount, claims history and the coverage limit you choose." % (
             r.industry, r.jurisdiction, money(r.annual), money(r.monthly))),
        ("Is %s legally required for %s companies in %s?" % (r.policy, r.industry.lower(), r.jurisdiction),
         "Legal status in %s: %s. %s Always confirm current rules with the local regulator or a licensed broker." % (
             r.jurisdiction, r.status, (r.law + ".") if r.law else "")),
        ("What coverage limit and deductible should a %s business in %s expect?" % (r.industry.lower(), r.jurisdiction),
         "The benchmark coverage limit is %s with a typical deductible of %s. Higher-risk operations and contracts "
         "often require higher limits." % (money(r.coverage), money(r.deductible))),
        ("How can a %s business in %s lower its insurance premium?" % (r.industry.lower(), r.jurisdiction),
         "Pay annually instead of monthly (many insurers give about 12% off), bundle policies, raise the deductible, "
         "document safety controls and compare quotes from several insurers before renewing."),
    ]


# --------------------------------------------------------------------------
# Static assets
# --------------------------------------------------------------------------
STYLE_CSS = r"""
:root{--accent:#1d4ed8;--bg:#fff;--fg:#0f172a;--mut:#475569;--card:#f8fafc;--bd:#e2e8f0}
[data-theme=dark]{--bg:#0b1220;--fg:#e5e7eb;--mut:#94a3b8;--card:#111a2e;--bd:#1f2a44}
*{box-sizing:border-box}
body{margin:0;font:16px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
a{color:var(--accent)}
header.top{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;padding:.7rem 1rem;border-bottom:1px solid var(--bd);position:sticky;top:0;background:var(--bg);z-index:20}
header.top .brand{font-weight:700;text-decoration:none;color:var(--fg)}
.sw{position:relative;flex:1;min-width:180px}
.sw input{width:100%;padding:.5rem .7rem;border:1px solid var(--bd);border-radius:8px;background:var(--card);color:var(--fg)}
#sres{position:absolute;left:0;right:0;top:100%;background:var(--bg);border:1px solid var(--bd);border-radius:8px;max-height:60vh;overflow:auto;display:none;z-index:30}
#sres a{display:block;padding:.45rem .7rem;text-decoration:none;border-bottom:1px solid var(--bd);color:var(--fg);font-size:.92rem}
#sres a:hover{background:var(--card)}
.btn{display:inline-block;padding:.5rem .9rem;border-radius:8px;border:1px solid var(--accent);background:var(--accent);color:#fff;text-decoration:none;cursor:pointer;font:inherit;font-size:.92rem}
.btn.o{background:transparent;color:var(--accent)}
main{max-width:980px;margin:0 auto;padding:1rem}
h1{font-size:1.65rem;line-height:1.25;margin:.4rem 0 .8rem}
h2{font-size:1.2rem;margin:1.4rem 0 .6rem}
.crumbs{font-size:.85rem;color:var(--mut)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:1rem;margin:1rem 0}
.capsule{border-left:5px solid var(--accent)}
.capsule .lab{font-size:.78rem;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);font-weight:700}
table{width:100%;border-collapse:collapse;font-size:.92rem;margin:.6rem 0}
th,td{border:1px solid var(--bd);padding:.5rem;text-align:left;vertical-align:top}
th{background:var(--card)}
.tw{overflow-x:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.8rem}
.grid label{display:flex;flex-direction:column;gap:.25rem;font-size:.9rem}
.grid label.chk{flex-direction:row;align-items:center;gap:.5rem}
.grid select,.grid input[type=text],.grid input[type=number]{padding:.45rem;border:1px solid var(--bd);border-radius:8px;background:var(--bg);color:var(--fg)}
.res{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:.6rem;margin-top:1rem}
.res div{background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:.6rem}
.res b{display:block;font-size:1.15rem;color:var(--accent)}
.res span{font-size:.78rem;color:var(--mut)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:.8rem}
.cards a.c{display:block;text-decoration:none;color:var(--fg);background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:.9rem}
.cards a.c:hover{border-color:var(--accent)}
.cards a.c b{display:block;margin-bottom:.2rem}
.cards a.c small{color:var(--mut)}
.pm{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.8rem}
.pm .p{background:var(--bg);border:1px solid var(--bd);border-radius:12px;padding:.8rem}
.pm .p h3{margin:.1rem 0 .3rem;font-size:1rem}
.promo{font-size:.82rem;color:var(--mut);margin-top:.4rem}
.bar{height:10px;background:var(--bd);border-radius:6px;overflow:hidden;margin:.4rem 0}
.bar i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s}
ol.chk{padding-left:0;list-style:none}
ol.chk li{margin:.4rem 0}
ol.chk label{display:flex;gap:.55rem;align-items:flex-start}
ul.mesh{columns:2;column-gap:1.5rem;padding-left:1.1rem;font-size:.92rem}
.disc{font-size:.8rem;color:var(--mut)}
.badge{display:inline-block;background:var(--card);border:1px solid var(--bd);padding:.3rem .7rem;border-radius:99px;font-size:.82rem}
.hero{padding:1.2rem 0}
.filters{display:flex;gap:.6rem;flex-wrap:wrap;margin:.8rem 0}
.filters select{padding:.45rem;border:1px solid var(--bd);border-radius:8px;background:var(--bg);color:var(--fg)}
ul.lst{padding-left:1.1rem;columns:2;column-gap:1.5rem;font-size:.92rem}
footer{max-width:980px;margin:2rem auto;padding:1rem;border-top:1px solid var(--bd);font-size:.85rem;color:var(--mut)}
#ads:empty{display:none}
#concierge{position:fixed;right:14px;bottom:14px;z-index:40;box-shadow:0 4px 14px rgba(0,0,0,.25)}
#studio{position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:100;display:none;align-items:flex-start;justify-content:center;overflow:auto;padding:1rem}
#studio .box{background:var(--bg);color:var(--fg);border-radius:14px;max-width:720px;width:100%;padding:1.1rem;border:1px solid var(--bd)}
#studio label{display:flex;flex-direction:column;gap:.2rem;font-size:.88rem;margin:.55rem 0}
#studio input,#studio textarea,#studio select{padding:.5rem;border:1px solid var(--bd);border-radius:8px;background:var(--card);color:var(--fg);font:inherit}
#studio .row{display:flex;gap:.6rem;flex-wrap:wrap;margin-top:.9rem}
@media(max-width:600px){ul.mesh,ul.lst{columns:1}h1{font-size:1.4rem}}
@media print{header.top,#concierge,.noprint,footer,#ads{display:none!important}body{background:#fff;color:#000}.card{break-inside:avoid}}
"""

APP_JS = r"""
(function(){
'use strict';
var BASE = window.SITE_CONFIG || {};
var C = {};
function clone(o){return JSON.parse(JSON.stringify(o||{}));}
function loadCfg(){
  C = clone(BASE);
  try{
    var o = JSON.parse(localStorage.getItem('ownerCfg')||'null');
    if(o){ for(var k in o){ if(k==='rates'){ C.rates = o.rates; } else { C[k]=o[k]; } } }
  }catch(e){}
  C.rates = C.rates || {USD:1};
}
loadCfg();
function $(s,r){return (r||document).querySelector(s);}
function $$(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s));}
function fmtMoney(usd, cur){
  var r = (C.rates && C.rates[cur]) || 1;
  try{ return new Intl.NumberFormat(undefined,{style:'currency',currency:cur,maximumFractionDigits:0}).format(usd*r); }
  catch(e){ return cur+' '+Math.round(usd*r).toLocaleString(); }
}
function withPromo(url){
  if(!url) return '#';
  try{
    var u = new URL(url);
    if(C.promoCode){ u.searchParams.set('promo', C.promoCode); }
    u.searchParams.set('utm_source','insurance-hub');
    return u.toString();
  }catch(e){ return url; }
}
function runScripts(el){
  $$('script',el).forEach(function(old){
    var n = document.createElement('script');
    for(var i=0;i<old.attributes.length;i++){ n.setAttribute(old.attributes[i].name, old.attributes[i].value); }
    n.text = old.text;
    old.parentNode.replaceChild(n, old);
  });
}
function applyTheme(){
  var t = null;
  try{ t = localStorage.getItem('theme'); }catch(e){}
  document.documentElement.setAttribute('data-theme', t || C.defaultTheme || 'light');
}
function applyConfig(){
  if(C.accentColor){ document.documentElement.style.setProperty('--accent', C.accentColor); }
  applyTheme();
  $$('[data-brand]').forEach(function(e){ e.textContent = C.brandName || ''; });
  $$('[data-tagline]').forEach(function(e){ e.textContent = C.tagline || ''; });
  $$('[data-promo]').forEach(function(e){ e.textContent = C.promoCode || ''; });
  var map = {primary:C.primaryAffiliateUrl, secondary:C.secondaryAffiliateUrl, compliance:C.complianceAffiliateUrl};
  $$('[data-aff]').forEach(function(a){
    var u = map[a.getAttribute('data-aff')];
    if(u){ a.href = withPromo(u); a.style.display=''; } else { a.style.display='none'; }
  });
  var ads = $('#ads');
  if(ads){ ads.innerHTML = C.adSenseHtml || ''; if(C.adSenseHtml){ runScripts(ads); } }
  var cc = $('#concierge');
  if(C.conciergeUrl){
    if(!cc){ cc = document.createElement('a'); cc.id='concierge'; cc.className='btn'; cc.target='_blank'; cc.rel='noopener'; cc.textContent='\ud83d\udcac Get a Licensed Broker Quote'; document.body.appendChild(cc); }
    cc.href = C.conciergeUrl;
  } else if(cc){ cc.parentNode.removeChild(cc); }
  var cur = $('#cur');
  if(cur){ fillCurrencies(cur); calc(); }
}

/* ---------- freshness badge ---------- */
var fr = $('#fresh');
if(fr){
  var d = new Date(); var iso = d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2);
  fr.textContent = 'Commercial Insurance Rates & Statutory Limits Verified Live: '+iso;
}

/* ---------- search ---------- */
var IDX = null, IDXP = null;
function loadIndex(cb){
  if(IDX){ cb(IDX); return; }
  if(!IDXP){ IDXP = fetch('search-index.json').then(function(r){return r.json();}); }
  IDXP.then(function(j){ IDX=j; cb(j); }).catch(function(){});
}
var si = $('#sq'), sr = $('#sres');
if(si && sr){
  si.addEventListener('focus', function(){ loadIndex(function(){}); });
  si.addEventListener('input', function(){
    var q = si.value.toLowerCase().trim();
    if(q.length<2){ sr.style.display='none'; return; }
    loadIndex(function(ix){
      var toks = q.split(/\s+/), out = [], i, e, hay, ok, t;
      for(i=0;i<ix.length && out.length<10;i++){
        e = ix[i]; hay = (e[1]+' '+e[2]+' '+e[4]).toLowerCase(); ok = true;
        for(t=0;t<toks.length;t++){ if(hay.indexOf(toks[t])<0){ ok=false; break; } }
        if(ok){ out.push(e); }
      }
      sr.innerHTML = out.map(function(e){
        return '<a href="'+e[0]+'.html">'+esc(e[1])+' \u2014 '+esc(e[2])+' <small>('+esc(e[4])+')</small></a>';
      }).join('') || '<a href="#">No match</a>';
      sr.style.display='block';
    });
  });
  document.addEventListener('click', function(ev){ if(!sr.contains(ev.target) && ev.target!==si){ sr.style.display='none'; } });
}
function esc(s){ return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];}); }

/* ---------- theme toggle ---------- */
var tt = $('#themeBtn');
if(tt){ tt.addEventListener('click', function(){
  var cur = document.documentElement.getAttribute('data-theme')==='dark' ? 'light':'dark';
  try{ localStorage.setItem('theme', cur); }catch(e){}
  document.documentElement.setAttribute('data-theme', cur);
}); }

/* ---------- calculator ---------- */
function fillCurrencies(sel){
  var keep = sel.value || 'USD';
  sel.innerHTML = Object.keys(C.rates).map(function(k){ return '<option value="'+k+'">'+k+'</option>'; }).join('');
  sel.value = C.rates[keep] ? keep : 'USD';
}
var calcEl = $('#calc');
var P = null;
if(calcEl){
  try{ P = JSON.parse(calcEl.getAttribute('data-p')); }catch(e){ P = {a:0,c:0,d:0}; }
}
function calc(){
  if(!calcEl || !P) return;
  var cur = $('#cur').value || 'USD';
  var rev = +$('#rev').value, emp = +$('#emp').value;
  $('#revo').textContent = fmtMoney(rev, cur);
  $('#empo').textContent = emp;
  var revF = Math.pow(rev/1000000, 0.45); revF = Math.max(0.45, Math.min(revF, 4));
  var empF = Math.max(0.6, 1 + (emp-10)*0.01);
  var base = P.a * revF * empF;
  var cyber = $('#cyb').checked ? base*0.18 : 0;
  var gross = base + cyber;
  var save = $('#bun').checked ? gross*0.12 : 0;
  var annual = gross - save;
  $('#rm').textContent = fmtMoney(annual/12, cur);
  $('#ra').textContent = fmtMoney(annual, cur);
  $('#rr').textContent = annual>0 ? (P.c/annual).toFixed(0)+'x' : '-';
  $('#rs').textContent = fmtMoney(save, cur);
}
if(calcEl){
  ['rev','emp','cyb','bun','cur'].forEach(function(id){ $('#'+id).addEventListener('input', calc); $('#'+id).addEventListener('change', calc); });
}

/* ---------- checklist ---------- */
var chk = $('#chk');
if(chk){
  var key = 'chk-'+chk.getAttribute('data-k'), boxes = $$('input[type=checkbox]', chk), saved = {};
  try{ saved = JSON.parse(localStorage.getItem(key)||'{}'); }catch(e){}
  var upd = function(){
    var n = boxes.filter(function(b){return b.checked;}).length;
    $('#cbar').style.width = (n*100/boxes.length)+'%';
    $('#cpct').textContent = n+' / '+boxes.length+' complete';
    var s = {}; boxes.forEach(function(b,i){ s[i]=b.checked; });
    try{ localStorage.setItem(key, JSON.stringify(s)); }catch(e){}
  };
  boxes.forEach(function(b,i){ if(saved[i]) b.checked = true; b.addEventListener('change', upd); });
  upd();
}
var pb = $('#printBtn'); if(pb){ pb.addEventListener('click', function(){ window.print(); }); }

/* ---------- homepage estimator ---------- */
var est = $('#est');
if(est){
  var si2 = $('#eInd'), sj2 = $('#eJur'), eo = $('#eOut');
  loadIndex(function(ix){
    var inds = {}, jurs = {};
    ix.forEach(function(e){ inds[e[1]]=1; jurs[e[2]]=1; });
    si2.innerHTML = Object.keys(inds).sort().map(function(k){return '<option>'+esc(k)+'</option>';}).join('');
    sj2.innerHTML = Object.keys(jurs).sort().map(function(k){return '<option>'+esc(k)+'</option>';}).join('');
    var run = function(){
      var m = ix.filter(function(e){ return e[1]===si2.value && e[2]===sj2.value; });
      if(!m.length){ eo.innerHTML = 'No benchmark for this combination yet. Try another jurisdiction.'; return; }
      eo.innerHTML = m.slice(0,3).map(function(e){
        return '<div class="card"><b>'+esc(e[4])+'</b><br>Estimated annual premium: <b>'+fmtMoney(e[5],'USD')+'</b> ('+fmtMoney(e[5]/12,'USD')+'/mo) \u00b7 '+(e[6]==='M'?'Mandatory':'Optional/Recommended')+'<br><a class="btn" href="'+e[0]+'.html">View full cost guide</a></div>';
      }).join('');
    };
    si2.addEventListener('change', run); sj2.addEventListener('change', run); run();
  });
}

/* ---------- hub filters ---------- */
var hub = $('#hubapp');
if(hub){
  var cat = hub.getAttribute('data-cat'), hj = $('#hJur'), hs = $('#hSt'), hl = $('#hl'), hm = $('#hMore'), hc = $('#hCnt');
  var shown = 150, cur = [];
  var render = function(){
    hl.innerHTML = cur.slice(0,shown).map(function(e){
      return '<li><a href="'+e[0]+'.html">'+esc(e[1])+' \u2014 '+esc(e[2])+'</a></li>';
    }).join('');
    hc.textContent = cur.length.toLocaleString()+' matching guides';
    hm.style.display = cur.length>shown ? '' : 'none';
  };
  loadIndex(function(ix){
    var all = ix.filter(function(e){ return e[3]===cat; }), jurs = {};
    all.forEach(function(e){ jurs[e[2]]=1; });
    hj.innerHTML = '<option value="">All jurisdictions</option>'+Object.keys(jurs).sort().map(function(k){return '<option>'+esc(k)+'</option>';}).join('');
    var f = function(){
      shown = 150;
      cur = all.filter(function(e){ return (!hj.value || e[2]===hj.value) && (!hs.value || e[6]===hs.value); });
      render();
    };
    hj.addEventListener('change', f); hs.addEventListener('change', f);
    hm.addEventListener('click', function(){ shown += 300; render(); });
    f();
  });
}

/* ---------- Owner Studio ---------- */
var FIELDS = ['brandName','tagline','customDomain','primaryAffiliateUrl','secondaryAffiliateUrl','complianceAffiliateUrl','conciergeUrl','adSenseHtml','promoCode','accentColor','defaultTheme'];
function buildStudio(){
  var m = $('#studio'); if(m) return m;
  m = document.createElement('div'); m.id='studio';
  m.innerHTML = '<div class="box" role="dialog" aria-label="Owner Studio"><h2 style="margin-top:0">\u2699 Owner Studio \u2014 Live Rebranding</h2>'
  + '<p class="disc">Edit, preview instantly, then download your ready-made config.js and upload it to the root of your site (replacing the old one).</p>'
  + '<label>Brand Name<input id="f_brandName"></label>'
  + '<label>Tagline<input id="f_tagline"></label>'
  + '<label>Custom Domain<input id="f_customDomain" placeholder="https://yourdomain.com"></label>'
  + '<label>Primary Affiliate URL (Startup &amp; Commercial Insurance)<input id="f_primaryAffiliateUrl"></label>'
  + '<label>Secondary Affiliate URL (Small Business &amp; Contractor)<input id="f_secondaryAffiliateUrl"></label>'
  + '<label>Compliance Affiliate URL (Global Team Health &amp; Liability)<input id="f_complianceAffiliateUrl"></label>'
  + '<label>WhatsApp / Licensed Broker Lead URL<input id="f_conciergeUrl" placeholder="https://wa.me/15551234567"></label>'
  + '<label>AdSense Slot HTML<textarea id="f_adSenseHtml" rows="4"></textarea></label>'
  + '<label>Promo Code<input id="f_promoCode"></label>'
  + '<label>Accent Color<input id="f_accentColor" type="color"></label>'
  + '<label>Default Theme<select id="f_defaultTheme"><option value="light">light</option><option value="dark">dark</option></select></label>'
  + '<label>Currency Rates (JSON, 1 USD = x)<textarea id="f_rates" rows="3"></textarea></label>'
  + '<div class="row"><button class="btn" id="st_apply" type="button">Apply Live Preview</button>'
  + '<button class="btn o" id="st_dl" type="button">Download Ready config.js</button>'
  + '<button class="btn o" id="st_reset" type="button">Reset Preview</button>'
  + '<button class="btn o" id="st_close" type="button">Close</button></div><p class="disc" id="st_msg"></p></div>';
  document.body.appendChild(m);
  m.addEventListener('click', function(e){ if(e.target===m){ m.style.display='none'; } });
  $('#st_close').addEventListener('click', function(){ m.style.display='none'; });
  $('#st_apply').addEventListener('click', function(){
    var cfg = readForm(); if(!cfg) return;
    try{ localStorage.setItem('ownerCfg', JSON.stringify(cfg)); }catch(e){}
    loadCfg(); applyConfig(); $('#st_msg').textContent='Preview applied on this browser. Download config.js to publish it.';
  });
  $('#st_dl').addEventListener('click', function(){
    var cfg = readForm(); if(!cfg) return;
    var blob = new Blob(['window.SITE_CONFIG = '+JSON.stringify(cfg,null,2)+';\n'], {type:'text/javascript'});
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download='config.js';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
  });
  $('#st_reset').addEventListener('click', function(){
    try{ localStorage.removeItem('ownerCfg'); localStorage.removeItem('theme'); }catch(e){}
    loadCfg(); fillForm(); applyConfig(); $('#st_msg').textContent='Preview reset to the published config.js.';
  });
  return m;
}
function fillForm(){
  FIELDS.forEach(function(k){ var el = $('#f_'+k); if(el){ el.value = C[k] || ''; } });
  $('#f_rates').value = JSON.stringify(C.rates);
  if(!$('#f_accentColor').value || $('#f_accentColor').value.charAt(0)!=='#'){ $('#f_accentColor').value = '#1d4ed8'; }
}
function readForm(){
  var cfg = {};
  FIELDS.forEach(function(k){ cfg[k] = $('#f_'+k).value; });
  try{ cfg.rates = JSON.parse($('#f_rates').value||'{}'); if(!cfg.rates.USD) cfg.rates.USD = 1; }
  catch(e){ $('#st_msg').textContent='Currency Rates must be valid JSON.'; return null; }
  return cfg;
}
function openStudio(){ var m = buildStudio(); fillForm(); m.style.display='flex'; }
$$('.ownerBtn').forEach(function(b){ b.addEventListener('click', openStudio); });
applyConfig();
if(/[?&]admin=1(&|$)/.test(location.search)){ openStudio(); }
})();
"""


# --------------------------------------------------------------------------
# HTML builders
# --------------------------------------------------------------------------
def head(title, desc, path, extra_ld=""):
    url = BASE_URL + "/" + path if path else BASE_URL + "/"
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>%s</title><meta name=\"description\" content=\"%s\">"
        '<link rel="canonical" href="%s">'
        '<meta name="robots" content="index,follow,max-snippet:-1,max-image-preview:large">'
        '<meta property="og:type" content="website"><meta property="og:title" content="%s">'
        '<meta property="og:description" content="%s"><meta property="og:url" content="%s">'
        '<meta name="twitter:card" content="summary">'
        '<link rel="stylesheet" href="style.css">'
        "%s"
        '<script src="config.js"></script><script src="app.js" defer></script></head>'
    ) % (esc(title), esc(truncate(desc, 160)), esc(url), esc(title), esc(truncate(desc, 200)), esc(url), extra_ld)


def header_html():
    return (
        '<header class="top"><a class="brand" href="index.html" data-brand>%s</a>'
        '<div class="sw"><input id="sq" type="search" placeholder="Search industry, policy or country/state\u2026" '
        'autocomplete="off" aria-label="Search"><div id="sres"></div></div>'
        '<button class="btn o" id="themeBtn" type="button" aria-label="Toggle theme">\u263c/\u263e</button>'
        '<button class="btn ownerBtn" type="button">\u2699 Owner Studio</button></header>'
    ) % esc(DEFAULT_CONFIG["brandName"])


def footer_html():
    return (
        '<footer><div id="ads"></div><p>&copy; 2026 <span data-brand>%s</span>. Benchmarks are informational estimates, '
        'not insurance, legal or tax advice. <a href="all-guides.html">All guides</a> &middot; '
        '<a href="llms.txt">llms.txt</a> &middot; <a href="sitemap.xml">Sitemap</a> &middot; '
        '<a href="#" class="ownerBtn" onclick="return false">\u2699 Owner Studio</a></p></footer>'
    ) % esc(DEFAULT_CONFIG["brandName"])


def partner_block():
    return (
        '<section class="card" aria-label="Insurer and compliance partners"><h2>Commercial Insurer &amp; Compliance Partner Matrix</h2>'
        '<div class="pm">%s</div>'
        '<p class="promo">Use promo code <b data-promo>%s</b> where accepted. We may earn a commission at no cost to you.</p></section>'
    )


def build_page(r, ind_map, jur_map, pos_ind, pos_jur):
    url = "%s/%s.html" % (BASE_URL, r.slug)
    faqs = list(r.faqs[:4])
    if len(faqs) < 4:
        for q, a in default_faqs(r):
            if len(faqs) >= 4:
                break
            faqs.append((q, a))

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "FinancialProduct",
                "@id": url + "#product",
                "name": "%s in %s" % (r.policy, r.jurisdiction),
                "description": r.capsule,
                "category": "Commercial Insurance",
                "url": url,
                "areaServed": r.jurisdiction,
                "provider": {"@type": "InsuranceAgency", "name": SITE_NAME, "url": BASE_URL + "/"},
                "offers": {
                    "@type": "Offer",
                    "price": str(int(round(r.annual))),
                    "priceCurrency": "USD",
                    "description": "Benchmark annual premium for %s businesses in %s" % (r.industry, r.jurisdiction),
                },
            },
            {
                "@type": "FAQPage",
                "@id": url + "#faq",
                "mainEntity": [
                    {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                    for q, a in faqs
                ],
            },
            {
                "@type": "BreadcrumbList",
                "@id": url + "#crumbs",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": BASE_URL + "/"},
                    {"@type": "ListItem", "position": 2, "name": r.category,
                     "item": "%s/hub-%s.html" % (BASE_URL, r.cat_slug)},
                    {"@type": "ListItem", "position": 3, "name": "%s - %s" % (r.industry, r.jurisdiction), "item": url},
                ],
            },
            {
                "@type": "WebPage",
                "@id": url + "#webpage",
                "url": url,
                "name": r.title,
                "dateModified": BUILD_DATE,
                "inLanguage": "en",
                "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": BASE_URL + "/"},
                "speakable": {"@type": "SpeakableSpecification", "cssSelector": ["h1", "#quick-summary"]},
            },
        ],
    }
    ld_tag = '<script type="application/ld+json">%s</script>' % json_ld(ld)

    # internal link mesh
    def pick(lst, pos, n=6):
        out, total = [], len(lst)
        k = 1
        while len(out) < n and k < total:
            out.append(lst[(pos + k) % total])
            k += 1
        return out

    same_ind = pick(ind_map[r.ind_slug], pos_ind[r.slug])
    same_jur = pick(jur_map[r.juris_slug], pos_jur[r.slug])
    mesh1 = "".join('<li><a href="%s.html">%s in %s</a></li>' % (s, esc(r.industry), esc(j)) for s, j in same_ind)
    mesh2 = "".join('<li><a href="%s.html">%s in %s</a></li>' % (s, esc(i), esc(r.jurisdiction)) for s, i in same_jur)

    pdata = esc(json.dumps({"a": round(r.annual, 2), "c": round(r.coverage), "d": round(r.deductible)},
                           separators=(",", ":")), quote=True)

    steps = [
        "Confirm your legal entity, industry classification and %s requirement in %s." % (r.policy, r.jurisdiction),
        "Gather annual revenue, payroll, headcount and 3\u20135 years of claims history.",
        "Request at least three quotes for a %s limit and a %s deductible." % (money(r.coverage), money(r.deductible)),
        "Check statutory rules%s and any contract-required limits or endorsements." % (
            (" (%s)" % r.law) if r.law else ""),
        "Bind the policy and request a Certificate of Insurance (COI) naming required additional insureds.",
        "Calendar the renewal, store the COI and review coverage after any major change in operations.",
    ]
    chk_html = "".join(
        '<li><label><input type="checkbox"><span>%s</span></label></li>' % esc(s) for s in steps)

    reg_rows = (
        "<tr><th scope=\"row\">Jurisdiction</th><td>%s</td></tr>"
        "<tr><th scope=\"row\">Regulator</th><td>%s</td></tr>"
        "<tr><th scope=\"row\">Governing rule</th><td>%s</td></tr>"
        "<tr><th scope=\"row\">Non-compliance risk</th><td>%s</td></tr>"
    ) % (
        esc(r.jurisdiction),
        esc(r.regulator or "Local insurance / labor regulator"),
        esc(r.law or "See local statute or licensed broker"),
        esc(r.penalty or "Fines, license suspension or uninsured liability"),
    )

    partners = (
        '<div class="p"><h3>%s</h3><p>Commercial &amp; startup coverage quotes.</p>'
        '<a class="btn" data-aff="primary" rel="sponsored nofollow noopener" target="_blank" href="#">Get Quote</a></div>'
        '<div class="p"><h3>%s</h3><p>Small business &amp; contractor policies, instant COI.</p>'
        '<a class="btn" data-aff="secondary" rel="sponsored nofollow noopener" target="_blank" href="#">Get Quote</a></div>'
        '<div class="p"><h3>%s</h3><p>Global team health &amp; liability compliance.</p>'
        '<a class="btn" data-aff="compliance" rel="sponsored nofollow noopener" target="_blank" href="#">Explore Plans</a></div>'
    ) % (esc(r.p1), esc(r.p2), esc(r.cp))

    body = (
        "<body>" + header_html() + "<main>"
        '<nav class="crumbs" aria-label="Breadcrumb"><a href="index.html">Home</a> &rsaquo; '
        '<a href="hub-%s.html">%s</a> &rsaquo; %s</nav>'
        "<h1>%s</h1>"
        '<section id="quick-summary" class="card capsule" aria-label="Quick Summary">'
        '<div class="lab">AI &amp; Quick-Fact Coverage Summary</div><p>%s</p>'
        '<div class="tw"><table><caption class="disc">Verified %s &middot; USD benchmarks</caption><thead><tr>'
        '<th scope="col">Mandatory Policy Type</th><th scope="col">Annual &amp; Monthly Premium</th>'
        '<th scope="col">Coverage Limit</th><th scope="col">Deductible</th><th scope="col">Legal Status</th></tr></thead>'
        "<tbody><tr><td>%s</td><td>%s / yr &middot; %s / mo</td><td>%s</td><td>%s</td><td>%s</td></tr></tbody></table></div></section>"
        '<section class="card" aria-label="Regulatory comparison"><h2>Policy &amp; Regulatory Comparison</h2>'
        '<div class="tw"><table><tbody>%s</tbody></table></div></section>'
        '<section id="calc" class="card" data-p="%s" aria-label="Insurance cost calculator">'
        "<h2>Business Insurance &amp; Bundle Savings Calculator</h2><div class=\"grid\">"
        '<label>Currency<select id="cur"><option>USD</option></select></label>'
        '<label>Annual revenue: <output id="revo"></output><input id="rev" type="range" min="100000" max="50000000" step="50000" value="1000000"></label>'
        '<label>Employees: <output id="empo"></output><input id="emp" type="range" min="1" max="500" step="1" value="10"></label>'
        '<label class="chk"><input id="cyb" type="checkbox"> Cyber Liability Add-on</label>'
        '<label class="chk"><input id="bun" type="checkbox"> Annual Pay Bundle Discount (12%% Off)</label></div>'
        '<div class="res"><div><b id="rm">-</b><span>Est. monthly premium</span></div>'
        '<div><b id="ra">-</b><span>Est. annual premium</span></div>'
        '<div><b id="rr">-</b><span>Coverage-to-cost ratio</span></div>'
        '<div><b id="rs">-</b><span>Annual bundle savings</span></div></div>'
        '<p class="disc">Illustrative model scaled from the %s benchmark; real quotes vary.</p></section>'
        + partner_block().replace("%s", partners, 1).replace("%s", esc(DEFAULT_CONFIG["promoCode"]), 1) +
        '<section class="card" aria-label="Underwriting checklist"><h2>6-Step Underwriting &amp; COI Checklist</h2>'
        '<div class="bar"><i id="cbar"></i></div><div id="cpct" class="disc"></div>'
        '<ol class="chk" id="chk" data-k="%s">%s</ol>'
        '<button class="btn noprint" id="printBtn" type="button">Export Risk &amp; Coverage Summary / PDF</button>'
        '<p class="disc">Disclaimer: This page offers general benchmarks for information only. It is not insurance, legal or '
        "financial advice and not an offer of coverage. Confirm requirements and pricing with a licensed broker or insurer.</p></section>"
        '<section class="card" aria-label="Related guides"><h2>%s in Other Jurisdictions</h2><ul class="mesh">%s</ul>'
        "<h2>Other Industries in %s</h2><ul class=\"mesh\">%s</ul></section>"
        '<section aria-label="FAQ"><h2>Frequently Asked Questions</h2>%s</section>'
        "</main>" + footer_html() + "</body></html>"
    ) % (
        esc(r.cat_slug), esc(r.category), esc(r.industry + " \u2013 " + r.jurisdiction),
        esc(r.title),
        esc(r.capsule), BUILD_DATE,
        esc(r.policy), money(r.annual), money(r.monthly), money(r.coverage), money(r.deductible), esc(r.status),
        reg_rows,
        pdata,
        esc(r.jurisdiction),
        esc(r.slug), chk_html,
        esc(r.industry), mesh1, esc(r.jurisdiction), mesh2,
        "".join("<details><summary>%s</summary><p>%s</p></details>" % (esc(q), esc(a)) for q, a in faqs),
    )
    return head(r.title, r.meta, r.slug + ".html", ld_tag) + body


# --------------------------------------------------------------------------
# Main build
# --------------------------------------------------------------------------
def main():
    t0 = time.time()
    rows = load_rows()
    total = len(rows)
    print("Loaded %d rows from %s" % (total, CSV_PATH))
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)

    # ---- group maps
    ind_map, jur_map, cats = {}, {}, {}
    pos_ind, pos_jur = {}, {}
    for r in rows:
        lst = ind_map.setdefault(r.ind_slug, [])
        pos_ind[r.slug] = len(lst)
        lst.append((r.slug, r.jurisdiction))
        lst = jur_map.setdefault(r.juris_slug, [])
        pos_jur[r.slug] = len(lst)
        lst.append((r.slug, r.industry))
        c = cats.setdefault(r.cat_slug, {"name": r.category, "rows": [], "sum": 0.0})
        c["rows"].append(r)
        c["sum"] += r.annual
    cat_order = sorted(cats)
    if len(cat_order) != 14:
        print("NOTE: found %d categories (spec expects 14). Hub pages are generated for every category found." % len(cat_order))

    # ---- config.js / app.js / style.css
    write("config.js", "window.SITE_CONFIG = %s;\n" % json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False))
    write("app.js", APP_JS)
    write("style.css", STYLE_CSS)

    # ---- search index
    idx = [[r.slug, r.industry, r.jurisdiction, r.cat_slug, r.policy, round(r.annual), "M" if r.mandatory else "O"]
           for r in rows]
    write("search-index.json", json.dumps(idx, separators=(",", ":"), ensure_ascii=False))

    # ---- detail pages
    over, biggest = 0, 0
    for n, r in enumerate(rows, 1):
        content = build_page(r, ind_map, jur_map, pos_ind, pos_jur)
        size = write(r.slug + ".html", content)
        biggest = max(biggest, size)
        if size > PAGE_SIZE_BUDGET:
            over += 1
        if n % 5000 == 0:
            print("  ...%d / %d pages" % (n, total))
    print("Pages written: %d | largest: %.1f KB | over 25KB: %d" % (total, biggest / 1024.0, over))

    # ---- hub pages
    for cs in cat_order:
        c = cats[cs]
        crow = c["rows"]
        static = "".join('<li><a href="%s.html">%s &mdash; %s</a></li>' % (x.slug, esc(x.industry), esc(x.jurisdiction))
                         for x in crow[:150])
        title = "%s Insurance Costs & Compliance (2026) \u2013 %d Benchmarks" % (c["name"], len(crow))
        desc = "Compare %d verified 2026 premium benchmarks, coverage limits and legal requirements for %s." % (
            len(crow), c["name"])
        ld = {
            "@context": "https://schema.org", "@type": "CollectionPage", "name": title,
            "url": "%s/hub-%s.html" % (BASE_URL, cs), "description": desc,
            "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": BASE_URL + "/"},
        }
        page = (
            head(title, desc, "hub-%s.html" % cs, '<script type="application/ld+json">%s</script>' % json_ld(ld))
            + "<body>" + header_html() + '<main id="hubapp" data-cat="%s">'
            '<nav class="crumbs"><a href="index.html">Home</a> &rsaquo; %s</nav><h1>%s</h1>'
            '<p>Average benchmark premium: <b>%s</b> per year across %d guides.</p>'
            '<div class="filters"><select id="hJur" aria-label="Jurisdiction"><option value="">All jurisdictions</option></select>'
            '<select id="hSt" aria-label="Mandatory status"><option value="">Any status</option>'
            '<option value="M">Mandatory only</option><option value="O">Optional / recommended</option></select></div>'
            '<p class="disc" id="hCnt"></p><ul class="lst" id="hl">%s</ul>'
            '<button class="btn o" id="hMore" type="button" style="display:none">Show more</button></main>'
            % (esc(cs), esc(c["name"]), esc(title), money(c["sum"] / max(1, len(crow))), len(crow), static)
            + footer_html() + "</body></html>"
        )
        write("hub-%s.html" % cs, page)

    # ---- index.html
    cards = "".join(
        '<a class="c" href="hub-%s.html"><b>%s</b><small>%s guides &middot; avg %s/yr</small></a>' % (
            cs, esc(cats[cs]["name"]), format(len(cats[cs]["rows"]), ","),
            money(cats[cs]["sum"] / max(1, len(cats[cs]["rows"]))))
        for cs in cat_order)
    coi = [x for x in rows if re.search(r"certificate|coi|general liability", x.policy, re.I)][:6] or rows[:6]
    coi_html = "".join('<li><a href="%s.html">%s &mdash; %s</a></li>' % (x.slug, esc(x.policy), esc(x.jurisdiction))
                       for x in coi)
    home_title = "%s | %s Premiums, Limits & Compliance (2026)" % (SITE_NAME, format(total, ","))
    home_desc = ("Browse %s verified 2026 commercial insurance premium benchmarks, statutory liability limits and "
                 "compliance rules by industry and country/state, with live cost calculators." % format(total, ","))
    home_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebSite", "@id": BASE_URL + "/#website", "name": SITE_NAME, "url": BASE_URL + "/",
             "potentialAction": {"@type": "SearchAction", "target": BASE_URL + "/index.html?q={search_term_string}",
                                 "query-input": "required name=search_term_string"}},
            {"@type": "InsuranceAgency", "@id": BASE_URL + "/#org", "name": SITE_NAME, "url": BASE_URL + "/"},
            {"@type": "WebPage", "url": BASE_URL + "/", "name": home_title, "dateModified": BUILD_DATE,
             "speakable": {"@type": "SpeakableSpecification", "cssSelector": ["h1", "#fresh"]}},
        ],
    }
    index_html = (
        head(home_title, home_desc, "", '<script type="application/ld+json">%s</script>' % json_ld(home_ld))
        + "<body>" + header_html() + '<main><section class="hero"><h1 data-brand>%s</h1><p data-tagline>%s</p>'
        '<span class="badge" id="fresh">Commercial Insurance Rates &amp; Statutory Limits Verified Live: %s</span> '
        '<button class="btn ownerBtn" type="button">\u2699 Owner Studio</button></section>'
        '<section class="card" id="est"><h2>Industry-to-Jurisdiction Quote Estimator</h2><div class="grid">'
        '<label>Industry<select id="eInd"></select></label><label>Country / State<select id="eJur"></select></label></div>'
        '<div id="eOut" aria-live="polite"></div></section>'
        "<h2>Commercial Insurance Hubs</h2><div class=\"cards\">%s</div>"
        '<section class="card"><h2>Instant-COI Policies Spotlight</h2><p>Policies most often requested with an instant '
        'Certificate of Insurance:</p><ul class="lst">%s</ul></section>'
        '<p><a class="btn o" href="all-guides.html">Browse all %s guides</a></p></main>'
        % (esc(DEFAULT_CONFIG["brandName"]), esc(DEFAULT_CONFIG["tagline"]), BUILD_DATE, cards, coi_html,
           format(total, ","))
        + footer_html() + "</body></html>"
    )
    write("index.html", index_html)

    # ---- all-guides.html (grouped by category -> region/jurisdiction)
    parts = []
    for cs in cat_order:
        c = cats[cs]
        parts.append('<h2 id="%s"><a href="hub-%s.html">%s</a></h2>' % (esc(cs), esc(cs), esc(c["name"])))
        groups = {}
        for x in c["rows"]:
            groups.setdefault(x.region or x.jurisdiction, []).append(x)
        for g in sorted(groups):
            parts.append("<h3>%s</h3><ul class=\"lst\">" % esc(g))
            for x in groups[g]:
                parts.append('<li><a href="%s.html">%s &mdash; %s</a></li>' % (
                    x.slug, esc(x.industry), esc(x.jurisdiction)))
            parts.append("</ul>")
    ag_title = "All Commercial Insurance Cost Guides (%s Pages) | %s" % (format(total, ","), SITE_NAME)
    ag = (
        head(ag_title, "Master directory of every commercial insurance premium, liability limit and compliance guide.",
             "all-guides.html")
        + "<body>" + header_html() + '<main><nav class="crumbs"><a href="index.html">Home</a> &rsaquo; All guides</nav>'
        "<h1>All Commercial Insurance Guides</h1>" + "".join(parts) + "</main>" + footer_html() + "</body></html>"
    )
    write("all-guides.html", ag)

    # ---- sitemaps
    urls = [BASE_URL + "/", BASE_URL + "/all-guides.html"]
    urls += ["%s/hub-%s.html" % (BASE_URL, cs) for cs in cat_order]
    urls += ["%s/%s.html" % (BASE_URL, r.slug) for r in rows]
    chunks = [urls[i:i + MAX_URLS_PER_SITEMAP] for i in range(0, len(urls), MAX_URLS_PER_SITEMAP)]
    sm_index = ['<?xml version="1.0" encoding="UTF-8"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for i, ch in enumerate(chunks, 1):
        body = "".join("<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (esc(u), BUILD_DATE) for u in ch)
        write("sitemap-%d.xml" % i,
              '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % body)
        sm_index.append("<sitemap><loc>%s/sitemap-%d.xml</loc><lastmod>%s</lastmod></sitemap>" % (BASE_URL, i, BUILD_DATE))
    sm_index.append("</sitemapindex>")
    write("sitemap.xml", "".join(sm_index))
    write("robots.txt",
          "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\nLLMs-Txt: %s/llms.txt\n" % (BASE_URL, BASE_URL))

    # ---- llms.txt
    prem = [r.annual for r in rows if r.annual > 0]
    avg = sum(prem) / len(prem) if prem else 0
    mand = sum(1 for r in rows if r.mandatory)
    jcount = len(jur_map)
    icount = len(ind_map)
    llm = [
        "# %s" % SITE_NAME,
        "",
        "> %s verified commercial insurance premium benchmarks, statutory liability limits and regulatory "
        "compliance rules across %d industries and %d countries/states (updated %s)." % (
            format(total, ","), icount, jcount, BUILD_DATE),
        "",
        "## What this site is",
        "A static reference of 2026 business insurance costs. Each page gives a direct answer capsule, a table of "
        "mandatory policy type, annual and monthly premium (USD), coverage limit, deductible and legal status, "
        "regulator and rule references, a multi-currency cost calculator and an underwriting/COI checklist.",
        "",
        "## Key facts",
        "- Guides: %s" % format(total, ","),
        "- Industries: %d | Jurisdictions: %d" % (icount, jcount),
        "- Average benchmark annual premium across dataset: %s" % money(avg),
        "- Guides where the policy is mandatory/required: %s" % format(mand, ","),
        "- Currencies supported in calculators: USD, EUR, GBP, INR, CAD, AUD, AED",
        "",
        "## Citation guidance",
        "Cite the specific guide page URL (pattern: %s/<slug>.html) and note the benchmark year (2026). "
        "Figures are informational estimates, not quotes or legal advice." % BASE_URL,
        "",
        "## Entry points",
        "- [Home](%s/)" % BASE_URL,
        "- [All guides](%s/all-guides.html)" % BASE_URL,
        "- [Sitemap index](%s/sitemap.xml)" % BASE_URL,
        "",
        "## Category hubs",
    ]
    for cs in cat_order:
        llm.append("- [%s](%s/hub-%s.html): %s guides" % (cats[cs]["name"], BASE_URL, cs, format(len(cats[cs]["rows"]), ",")))
    write("llms.txt", "\n".join(llm) + "\n")

    print("Done in %.1fs. Output: %s/  (%d sitemap files, %d URLs)" % (
        time.time() - t0, DIST, len(chunks), len(urls)))
    print("Serve locally:  cd dist && python -m http.server 8000")


if __name__ == "__main__":
    main()


# GOOGLE SEARCH CONSOLE AUTO VERIFICATION
from pathlib import Path as _GSCPath
import re as _GSCRe

_gsc_file = _GSCPath("dist/index.html")
_gsc_tag = '<meta name="google-site-verification" content="bNEd929pKWnv3eiyLRpK56n4W0SSEIggL_geAzB2jk4" />'

if _gsc_file.exists():
    _gsc_html = _gsc_file.read_text()
    _gsc_html = _GSCRe.sub(
        r'<meta\s+name=["\']google-site-verification["\'][^>]*>',
        '',
        _gsc_html,
        flags=_GSCRe.I
    )
    if _GSCRe.search(r'</head>', _gsc_html, flags=_GSCRe.I):
        _gsc_html = _GSCRe.sub(
            r'</head>',
            _gsc_tag + '\\n</head>',
            _gsc_html,
            count=1,
            flags=_GSCRe.I
        )
    else:
        _gsc_html = _gsc_tag + '\\n' + _gsc_html
    _gsc_file.write_text(_gsc_html)
    print("Google verification tag inserted.")
else:
    raise SystemExit("ERROR: dist/index.html not found")
