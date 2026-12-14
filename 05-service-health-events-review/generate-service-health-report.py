"""Bounded read-only Service Health adapter; build_tool.py embeds the report UI."""

import base64
import binascii
import copy
import csv
import hashlib
import html
import io
import json
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4


SUBSCRIPTION_ID = "<APPROVED_SUBSCRIPTION_ID>"
TENANT_ID = "<APPROVED_TENANT_ID>"
MANAGED_IDENTITY_CLIENT_ID = "<APPROVED_UAMI_CLIENT_ID>"
CLIENT_NAME = "Customer"
# Here goes the customer's logo, privately configured as a validated PNG/JPEG
# data URI. Keep generic Git source empty. Use adjacent strings <10K per line.
COMPANY_LOGO_DATA_URI = ""
COMPANY_LOGO_ALT_TEXT = "Customer logo"

API_VERSION = "2025-05-01"
ORIGIN = "https://management.azure.com"
OUTPUT_DIRECTORY = "service-health-reports"
ARTIFACT_BYTES = 4_800_000
TRANSPORT_BYTES = 3_500
MAX_LOGO_BYTES = 100_000
MAX_LOGO_DIMENSION = 2048
RETAINED_LOOKBACK_DAYS = 365
MAX_REQUESTED_DAYS = 93
MAX_PAGES = 25
MAX_SOURCE_RECORDS = 5_000
MAX_EVENT_RECORDS = 500
MAX_RESPONSE_BYTES = 20_000_000
MAX_HTTP_ATTEMPTS = 250
MAX_COLLECTION_SECONDS = 180
MAX_JSON_DEPTH = 50
EVENT_TYPES = ("ServiceIssue", "PlannedMaintenance")
# The source applies this filter itself; the API rejects every other eventType filter form tried (400 InvalidODataQueryOptions).
UPSTREAM_EXCLUDED_EVENT_TYPES = ("HealthAdvisory",)
UPSTREAM_FILTER = "properties/eventType ne 'HealthAdvisory'"
TEMPORAL_SCOPES = ("all", "requested_updates", "active_now", "future_maintenance")
COMPLETE_SOURCE_STATUSES = ("complete", "successful_empty", "successful_empty_in_scope")
SCHEMA_VERSION = "service-health-events-v2"
HTML_TARGET_BYTES = 2_500_000
HTML_UPDATE_LIMITS = (20, 10, 5, 3, 2, 1)
REPEATED_VALUE_MIN_BYTES = 256
SAME_AS = "$same_as"
NOT_IN_HTML = "$not_in_html"
SNAPSHOT_FILE_FALLBACK = "the -snapshot.json file delivered with this report"

# BEGIN BUILD-TIME ASSETS
HTML_TEMPLATE = (
    '<!doctype html>\n<!--\nTHESIS: A temporal review register keeps published communications separate from'
    ' observed workload health; it refuses the health-score dashboard.\nOWN-WORLD: Charcoal #1E1C18 hero w'
    'ith yellow #FBC807 accents frames white evidence cards; shared report-family pills name event types '
    'and source states.\nSTORY: Read the review status and counts, follow a review step or temporal lane, '
    'read a communication beside its resource receipts, then check the source ledger.\nFIRST VIEWPORT: Pro'
    'duct mark (or the configured customer logo), review status, numbers sentence, UTC chips, type/state '
    'distribution and KPI cards.\nFORM: Temporal register with adjacent evidence dossier. Narrow screens s'
    'tack without removing evidence. Print is an A4 layout of the same HTML.\n-->\n<html lang="en">\n<head>\n'
    '<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n<meta ht'
    'tp-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-sr'
    'c \'unsafe-inline\'; img-src data:; connect-src \'none\'; base-uri \'none\'; form-action \'none\'">\n<title>S'
    'ervice Health review</title>\n<style>\n:root{color-scheme:light;--yellow:#fbc807;--charcoal:#1e1c18;--'
    'paper:#f3f4f5;--soft:#f4f5f7;--hover:#f8f9fa;--ink:#1f2328;--title:#16181b;--muted:#555b61;--line:#e'
    '1e4e8;--line2:#c4c9cf;\n--link:#155da4;--focus:#155da4;--crit:#b42318;--crit-bg:#fee4e2;--crit-bar:#d'
    '92d20;--med:#93370d;--med-bg:#fef0c7;--med-bar:#f79009;--low:#175cd3;--low-bg:#d1e9ff;\n--info:#34405'
    '4;--info-bg:#eaecf0;--info-bar:#98a2b3;--hero-muted:#d4d0c8;--hero-line:rgba(255,255,255,.22);--shad'
    'ow:0 1px 2px rgba(16,24,40,.05),0 8px 24px rgba(16,24,40,.06);\n--font:"Segoe UI",system-ui,-apple-sy'
    'stem,sans-serif;--mono:ui-monospace,"Cascadia Mono",Consolas,monospace}\n*{box-sizing:border-box}\nhtm'
    'l{scroll-behavior:smooth;scroll-padding-top:76px;scrollbar-color:var(--line2) var(--paper);-webkit-t'
    'ext-size-adjust:100%}\nbody{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 var(--fo'
    'nt);font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}\n::selection{background:rgb'
    'a(251,200,7,.5);color:var(--charcoal)}\nbutton,input,select{font:inherit;color:inherit}\na{color:var(-'
    '-link);text-underline-offset:3px}\n:focus-visible{outline:3px solid var(--focus);outline-offset:2px}\n'
    'h1,h2,h3,h4,p{margin:0}\nh1,h2,h3,h4{line-height:1.3;text-wrap:balance;color:var(--title)}\np{max-widt'
    'h:75ch}\n.mono{font:13px/1.6 var(--mono);overflow-wrap:break-word}\n.muted{color:var(--muted)}.nowrap{'
    'white-space:nowrap}.small{font-size:13.5px}\n.sr-only{position:absolute;width:1px;height:1px;margin:-'
    '1px;padding:0;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}\n.skip{position:absolut'
    'e;top:-80px;left:12px;z-index:30;padding:10px 14px;border-radius:10px;background:var(--yellow);color'
    ':var(--charcoal);font-weight:600}\n.skip:focus{top:12px}\n[hidden]{display:none!important}\n.bar{positi'
    'on:sticky;top:0;z-index:20;display:flex;align-items:center;gap:20px;min-height:60px;padding:8px clam'
    'p(16px,4vw,40px);background:#fff;border-bottom:1px solid var(--line)}\n.brand{display:flex;align-item'
    's:center;min-width:0;color:var(--charcoal);text-decoration:none}\n.brand-logo img{display:block;heigh'
    't:36px;width:auto;max-width:200px;object-fit:contain;margin-right:12px}\n.logo-placeholder,.brand:has'
    '(img) .wordmark,.chip-brand{display:none}\n.bar:has(img) .chip-brand{display:inline}\n.wordmark{font-s'
    'ize:17px;font-weight:700;letter-spacing:-.01em;white-space:nowrap}\n.sections{display:flex;gap:2px}\n.'
    'sections a{padding:8px 12px;border-radius:10px;color:var(--muted);font-size:14px;font-weight:600;tex'
    't-decoration:none}\n.sections a:hover{background:var(--soft);color:var(--ink)}\n.acts{margin-left:auto'
    ';display:flex;align-items:center;gap:10px}\n.chip{padding:5px 11px;border:1px solid var(--line2);bord'
    'er-radius:999px;color:var(--muted);font-size:12.5px;font-weight:600;white-space:nowrap}\n.btn{display'
    ':inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 16px;border:1px solid var(--charco'
    'al);border-radius:10px;background:var(--charcoal);color:#fff;font-size:14px;font-weight:700;cursor:p'
    'ointer;white-space:nowrap}\n.btn:hover{background:#3a362f}\nsvg{width:16px;height:16px;flex:none}\n.her'
    'o{position:relative;padding:clamp(28px,4.5vw,52px) clamp(16px,4vw,40px) 104px;background:linear-grad'
    'ient(160deg,#28251f 0%,var(--charcoal) 55%,#151410 100%);color:#fff}\n.hero::before{content:"";positi'
    'on:absolute;inset:0 0 auto;height:4px;background:var(--yellow)}\n.hero-in{max-width:1320px;margin:0 a'
    'uto;display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:24px 48px;align-items:start}\n.kicker{'
    'margin-bottom:10px;color:var(--yellow);font-size:13px;font-weight:700;letter-spacing:.08em;text-tran'
    'sform:uppercase}\n.hero h1{margin-bottom:12px;color:#fff;font-size:clamp(32px,4vw,44px);line-height:1'
    '.1;font-weight:700;letter-spacing:-.02em}\n.lead{max-width:62ch;font-size:17px}\n.sum{margin-top:10px;'
    'color:var(--hero-muted)}.sum b{color:#fff}\n.meta{display:flex;flex-wrap:wrap;gap:8px;margin-top:20px'
    '}\n.meta span{padding:4px 11px;border:1px solid var(--hero-line);border-radius:999px;color:var(--hero'
    '-muted);font-size:12.5px;white-space:nowrap}\n.meta .prov{border-color:var(--yellow);background:var(-'
    '-yellow);color:var(--charcoal);font-weight:700;letter-spacing:.02em}\n.signal{padding:20px 22px;borde'
    'r:1px solid var(--hero-line);border-radius:16px;background:rgba(255,255,255,.06)}\n.signal .k{color:v'
    'ar(--hero-muted);font-size:13px;font-weight:600}\n.signal .v{margin-top:6px;color:var(--yellow);font-'
    'size:26px;line-height:1.15;font-weight:700}\n.signal.neutral .v{color:#fff}\n.signal .d{margin-top:8px'
    ';color:var(--hero-muted);font-size:14px}\n.dist{grid-column:1/-1}\n.dist-head{display:flex;flex-wrap:w'
    'rap;justify-content:space-between;gap:4px 16px;margin-bottom:8px;color:var(--hero-muted);font-size:1'
    '3.5px}\n.dist-head b,.legend b{color:#fff}\n.track{display:flex;height:12px;border-radius:999px;overfl'
    'ow:hidden;background:rgba(255,255,255,.14)}\n.track i{display:block;height:100%}.track i+i{box-shadow'
    ':-2px 0 0 var(--charcoal)}\n.unk{background:repeating-linear-gradient(135deg,#98a2b3 0 4px,#5d6673 4p'
    'x 8px)}\n.legend{display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:10px;color:var(--hero-muted);fon'
    't-size:13.5px}\n.legend span{display:inline-flex;align-items:center;gap:7px}\n.legend i{display:inline'
    '-block;width:10px;height:10px;border-radius:3px}\n.wrap{max-width:1400px;margin:0 auto;padding:0 clam'
    'p(16px,4vw,40px) 40px}\n.kpis{position:relative;z-index:2;display:grid;grid-template-columns:repeat(6'
    ',minmax(0,1fr));gap:14px;margin-top:-64px}\n.kpis:empty{display:none}\n.kpi{min-width:0;padding:16px 1'
    '8px;border:1px solid var(--line);border-radius:16px;background:#fff;box-shadow:var(--shadow)}\n.kpi .'
    'v{color:var(--title);font-size:36px;line-height:1;font-weight:700;letter-spacing:-.02em}\n.kpi .l{mar'
    'gin-top:8px;font-size:14px;font-weight:600}\n.kpi .s{margin-top:4px;color:var(--muted);font-size:12.5'
    'px;line-height:1.4}\n.kpi.warn{border-color:#f5c46b}.kpi.warn .v{color:var(--med)}\n.sim{display:flex;'
    'align-items:center;gap:10px;max-width:none;margin-top:16px;padding:10px 16px;border:1px solid #fedf8'
    '9;border-radius:12px;background:repeating-linear-gradient(135deg,#fffaeb 0 12px,#fef0c7 12px 24px);c'
    'olor:#7a2e0e;font-size:14px;font-weight:600}\n.error{margin-top:16px;padding:16px 20px;border-radius:'
    '12px;background:var(--crit-bg);color:var(--crit)}\n.card{min-width:0;padding:20px 24px;border:1px sol'
    'id var(--line);border-radius:16px;background:#fff;box-shadow:var(--shadow)}\n.card>h2{font-size:19px;'
    'font-weight:700}\n.sub{margin:4px 0 16px;color:var(--muted);font-size:13.5px}\n.overview{display:grid;'
    'grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start;margin-top:24px}\n.stack{dis'
    'play:grid;gap:16px;min-width:0}\n.sh{display:flex;flex-wrap:wrap;justify-content:space-between;align-'
    'items:flex-end;gap:8px 24px;margin-bottom:14px}\n.sh h2{font-size:22px;font-weight:700;letter-spacing'
    ':-.01em}\n.sh p{margin-top:4px;color:var(--muted);font-size:14px}\n.counts{color:var(--muted);font-siz'
    'e:13.5px}\n.steps{display:grid;gap:14px;margin:0;padding:0;list-style:none;counter-reset:step}\n.steps'
    ' li{display:grid;grid-template-columns:28px minmax(0,1fr);gap:2px 12px;counter-increment:step}\n.step'
    's li::before{content:counter(step);grid-row:1/span 3;display:grid;place-items:center;width:28px;heig'
    'ht:28px;border-radius:50%;background:var(--charcoal);color:var(--yellow);font-size:13px;font-weight:'
    '700}\n.steps b{color:var(--title);font-weight:650}\n.steps p{color:var(--muted);font-size:13.5px}\n.go{'
    'justify-self:start;margin-top:4px;padding:2px 0;border:0;background:none;color:var(--link);font-size'
    ':13.5px;font-weight:600;text-decoration:underline;text-underline-offset:3px;cursor:pointer}\n.named{d'
    'isplay:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px 28px}\n.named h3{margin-bottom:10p'
    'x;color:var(--muted);font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase}\n.'
    'bars{display:grid;gap:10px}\n.brow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 10px'
    ';align-items:baseline;font-size:13.5px}\n.brow span{overflow:hidden;text-overflow:ellipsis;white-spac'
    'e:nowrap}\n.brow i{grid-column:1/-1;display:block;height:6px;border-radius:999px;background:var(--sof'
    't);overflow:hidden}\n.brow i i{height:100%;min-width:3px;background:var(--charcoal)}\n.more{margin-top'
    ':10px;color:var(--muted);font-size:12.5px}\n.context-grid{display:grid;grid-template-columns:repeat(a'
    'uto-fit,minmax(170px,1fr));gap:16px 24px}\ndl{margin:0}dt{color:var(--muted);font-size:13px;font-weig'
    'ht:600}dd{margin:4px 0 0}\n.window-label{display:block;margin-top:6px;color:var(--muted);font-size:13'
    'px}\n.coverage-line{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-top:18px;paddi'
    'ng-top:14px;border-top:1px solid var(--line);font-size:14px}\n.limits{margin-top:8px;color:var(--mute'
    'd);font-size:13px}\n.pill{display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radi'
    'us:999px;font-size:12px;font-weight:650;line-height:1.5;white-space:nowrap}\n.pill::before{content:""'
    ';width:6px;height:6px;border-radius:50%;background:currentColor}\n.pill.incident{background:var(--cri'
    't-bg);color:var(--crit)}\n.pill.maintenance,.pill.partial{background:var(--med-bg);color:var(--med)}\n'
    '.pill.info{background:var(--low-bg);color:var(--low)}\n.pill.unknown{background:var(--info-bg);color:'
    'var(--info)}\n.review{margin-top:44px}\n.lanes{display:flex;flex-wrap:wrap;gap:8px}\n.lane{display:inli'
    'ne-flex;align-items:center;gap:8px;min-height:40px;padding:5px 6px 5px 14px;border:1px solid var(--l'
    'ine2);border-radius:999px;background:#fff;font-size:14px;font-weight:600;cursor:pointer}\n.lane span{'
    'min-width:30px;padding:1px 8px;border-radius:999px;background:var(--soft);font-size:13px;text-align:'
    'center}\n.lane:hover{background:var(--hover);border-color:var(--muted)}\n.lane[aria-pressed="true"]{bo'
    'rder-color:var(--charcoal);background:var(--yellow);color:var(--charcoal)}\n.lane[aria-pressed="true"'
    '] span{background:var(--charcoal);color:#fff}\n.lane-note{margin-top:10px;color:var(--muted);font-siz'
    'e:13px}\n.filters{display:grid;grid-template-columns:minmax(200px,1.6fr) repeat(3,minmax(130px,1fr)) '
    'auto;gap:12px;align-items:end;margin-top:16px;padding-top:16px;border-top:1px solid var(--line)}\nlab'
    'el{display:flex;flex-direction:column;gap:6px;min-width:0;font-size:13px;font-weight:600}\ninput,sele'
    'ct{width:100%;min-width:0;min-height:40px;padding:7px 12px;border:1px solid var(--line2);border-radi'
    'us:10px;background:#fff;font-size:14px;font-weight:400}\ninput::placeholder{color:var(--muted);opacit'
    'y:1}\n.ghost{min-height:40px;padding:0 14px;border:1px solid var(--line2);border-radius:10px;backgrou'
    'nd:#fff;font-size:14px;font-weight:600;cursor:pointer}\n.ghost:hover,a.download:hover{background:var('
    '--soft)}\n.ghost:disabled{background:var(--paper);color:var(--muted);cursor:default}\n.toolbar{display'
    ':flex;flex-wrap:wrap;align-items:center;gap:10px 16px;margin-top:16px;padding-top:14px;border-top:1p'
    'x solid var(--line)}\n.toolbar>div:first-child{flex:1 1 300px}\n#results{font-size:14px;font-weight:60'
    '0}\n.hint{color:var(--muted);font-size:13px}\n.dl{display:flex;flex-wrap:wrap;align-items:center;gap:8'
    'px}\na.download{display:inline-flex;align-items:center;gap:7px;min-height:36px;padding:0 12px;border:'
    '1px solid var(--line2);border-radius:10px;background:#fff;color:var(--ink);font-size:13.5px;font-wei'
    'ght:600;text-decoration:none;white-space:nowrap}\n.workbench{display:grid;grid-template-columns:minma'
    'x(0,1.45fr) minmax(360px,1fr);gap:16px;align-items:start;margin-top:16px}\n.register{padding:0;overfl'
    'ow:hidden}\n.table-scroll{overflow-x:auto;background:linear-gradient(90deg,#fff 30%,rgba(255,255,255,'
    '0)) left/36px 100% no-repeat local,linear-gradient(270deg,#fff 30%,rgba(255,255,255,0)) right/36px 1'
    '00% no-repeat local,radial-gradient(farthest-side at 0 50%,rgba(16,24,40,.16),rgba(16,24,40,0)) left'
    '/14px 100% no-repeat scroll,radial-gradient(farthest-side at 100% 50%,rgba(16,24,40,.16),rgba(16,24,'
    '40,0)) right/14px 100% no-repeat scroll}\ntable{width:100%;border-collapse:collapse;text-align:left;f'
    'ont-size:14px}\n.events-table{min-width:600px}\n.events-table th:not(:first-child){width:1%}\nth{paddin'
    'g:0;border-bottom:1px solid var(--line);background:var(--soft);color:var(--info);font-size:12px;font'
    '-weight:700;letter-spacing:.04em;text-transform:uppercase;white-space:nowrap}\n.sort{display:flex;ali'
    'gn-items:center;gap:6px;width:100%;padding:11px 12px;border:0;background:none;font:inherit;letter-sp'
    'acing:inherit;text-transform:inherit;text-align:left;cursor:pointer}\n.sort::after{content:"";border:'
    '4px solid transparent;border-top-color:currentColor;transform:translateY(2px);opacity:.3}\nth[aria-so'
    'rt] .sort::after{opacity:1}\nth[aria-sort="ascending"] .sort::after{border-top-color:transparent;bord'
    'er-bottom-color:currentColor;transform:translateY(-2px)}\nth.n .sort{justify-content:flex-end}\ntd{pad'
    'ding:12px;border-bottom:1px solid var(--line);vertical-align:top}\nth:first-child .sort,td:first-chil'
    'd{padding-left:20px}\nth:last-child .sort,td:last-child{padding-right:20px}\ntbody tr:last-child td{bo'
    'rder-bottom:0}\ntbody tr:hover td{background:var(--hover)}\ntr.selected td,tr.selected:hover td{backgr'
    'ound:#fff6d1}\n.event-open{padding:0;border:0;background:none;color:var(--title);font-weight:650;line'
    '-height:1.4;text-align:left;overflow-wrap:break-word;cursor:pointer}\n.event-open:hover{text-decorati'
    'on:underline;text-underline-offset:3px}\n.row-meta{display:flex;flex-wrap:wrap;align-items:center;gap'
    ':6px 10px;margin-top:6px}\n.row-meta .mono{color:var(--muted)}\n.ts span{display:block;white-space:now'
    'rap}\n.ts .t,td small{display:block;color:var(--muted);font-size:13px}\ntd.n{text-align:right;white-sp'
    'ace:nowrap}\n.empty{padding:28px 20px;color:var(--muted)}\n.pager{display:flex;flex-wrap:wrap;justify-'
    'content:space-between;align-items:center;gap:10px;padding:12px 20px;border-top:1px solid var(--line)'
    ';color:var(--muted);font-size:13.5px}\n.detail h3{margin:12px 0 6px;font-size:19px;overflow-wrap:brea'
    'k-word}\n.detail h4{margin:22px 0 8px;font-size:15px}\n.detail p{overflow-wrap:break-word}\n.detail-gri'
    'd{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 20px;margin-top:16px}\n.detail '
    'dd{overflow-wrap:break-word}\n.event-labels{display:flex;flex-wrap:wrap;gap:6px}\n.source-copy{max-hei'
    'ght:240px;overflow:auto;white-space:pre-wrap;font-size:14px}\n.detail-note{margin-top:12px;padding:10'
    'px 14px;border-radius:10px;background:#eef4fb;color:#1c4f86;font-size:13px}\n.trim-note{max-width:non'
    'e;margin:0 0 14px;padding:10px 16px;border-radius:12px;background:#eef4fb;color:#1c4f86;font-size:14'
    'px}\n.history details{margin-top:8px;padding-top:8px}\n.history .source-copy{margin-top:8px}\n.uncertai'
    'nties{margin:8px 0 0;padding-left:20px;color:var(--info);font-size:13.5px}\n.uncertainties li{margin:'
    '4px 0}\ndetails{margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}\nsummary{font-size:'
    '13.5px;font-weight:600;cursor:pointer;overflow-wrap:break-word}\npre{max-height:420px;overflow:auto;m'
    'argin:10px 0 0;padding:12px 14px;border-radius:10px;background:var(--soft);color:#30363b;font:12px/1'
    '.6 var(--mono);white-space:pre-wrap;overflow-wrap:break-word}\n.resource-records details{margin-top:1'
    '0px}\n.res-meta{display:block;margin-left:16px;color:var(--muted);font-size:12.5px;font-weight:400}\n.'
    'ext{display:inline-flex;align-items:center;gap:5px;margin-top:10px;font-size:13.5px;font-weight:600}'
    '\n.ledger{margin-top:44px}\n.ledger-stats{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}\n.led'
    'ger-list{padding:0;overflow:hidden}\n.source-entry{margin:0;padding:12px 20px;border-top:1px solid va'
    'r(--line)}\n.source-entry:first-child{border-top:0}\n.source-entry.bad{background:#fffbf0}\n.source-ent'
    'ry summary{display:list-item;font-size:14px}\n.source-entry summary .pill{margin-left:8px}\n.src-id{fo'
    'nt:600 13px var(--mono);overflow-wrap:break-word}\n.source-stats{display:block;margin-top:3px;color:v'
    'ar(--muted);font-size:13px;font-weight:400}\n.source-entry p{margin-top:8px;font-size:13px}\n.ledger-c'
    'ontext{max-width:none;padding:14px 20px;border-top:1px solid var(--line);background:var(--soft);colo'
    'r:var(--muted);font-size:13px}\n.method{margin-top:24px}\n.method ul{margin:10px 0 0;padding-left:20px'
    ';font-size:14px}\n.method li{max-width:85ch;margin:6px 0}\n.foot{display:flex;flex-wrap:wrap;justify-c'
    'ontent:space-between;gap:6px 16px;max-width:1400px;margin:0 auto;padding:4px clamp(16px,4vw,40px) 36'
    'px;color:var(--muted);font-size:13px}\n@media (min-width:1101px){.detail{position:sticky;top:76px;max'
    '-height:calc(100vh - 92px);overflow:auto;overscroll-behavior:contain}}\n@media (max-width:1180px){.kp'
    'is{grid-template-columns:repeat(3,minmax(0,1fr))}}\n@media (max-width:1100px){.workbench{grid-templat'
    'e-columns:minmax(0,1fr)}.filters{grid-template-columns:minmax(200px,1.5fr) 1fr 1fr}.filters label:la'
    'st-of-type{grid-column:1/3}}\n@media (max-width:1040px){.hero-in,.overview{grid-template-columns:minm'
    'ax(0,1fr)}.sections{display:none}}\n@media (max-width:640px){.chip{display:none}.bar{gap:12px}.hero{p'
    'adding-bottom:84px}.lead{font-size:16px}.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px'
    '}\n.kpi{padding:14px}.kpi .v{font-size:30px}.card{padding:16px}.named,.detail-grid{grid-template-colu'
    'mns:1fr}.lanes,.dl{display:grid;grid-template-columns:1fr 1fr}\n.lane{justify-content:space-between;b'
    'order-radius:12px;font-size:13.5px}.dl a.download{justify-content:center;min-height:44px;padding:4px'
    ' 10px;white-space:normal;text-align:center}.filters{grid-template-columns:1fr 1fr}\n.filters label:fi'
    'rst-child{grid-column:1/-1}.filters label:last-of-type{grid-column:auto}.events-table{min-width:560p'
    'x}.source-entry{padding:12px 16px}}\n@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto'
    '}}\n@page{size:A4;margin:14mm 12mm 16mm;@bottom-left{content:var(--print-foot,"Service Health review '
    '· Azure SRE Agent");font:8pt "Segoe UI",system-ui,sans-serif;color:#555b61}\n@bottom-right{content:"P'
    'age " counter(page) " of " counter(pages);font:8pt "Segoe UI",system-ui,sans-serif;color:#555b61}}\n@'
    'media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}\nhtml{scroll-padding-top:0}b'
    'ody{background:#fff;font-size:12px}\n.bar{position:static;min-height:0;padding:0 0 8px;border:0}.sect'
    'ions,.btn,.toolbar,.filters,.pager,.skip,.go,.sort::after,.foot{display:none!important}.chip{display'
    ':inline-block}\n.hero{padding:18px 22px 64px;border-radius:12px;overflow:hidden}.hero-in{grid-templat'
    'e-columns:minmax(0,1fr) 200px;gap:12px 24px}.kicker{font-size:11px;margin-bottom:6px}\n.hero h1{font-'
    'size:26px;margin-bottom:8px}.lead{font-size:12.5px}.sum,.signal .d,.dist-head,.legend{font-size:11px'
    '}.meta{margin-top:12px;gap:6px}.meta span{padding:2px 8px;font-size:11px}\n.signal{padding:12px 14px}'
    '.signal .k{font-size:11px}.signal .v{font-size:17px}.wrap{padding:0}\n.kpis{grid-template-columns:rep'
    'eat(6,minmax(0,1fr));gap:8px;margin-top:-48px}.kpi{padding:10px}.kpi .v{font-size:22px}.kpi .l,.kpi '
    '.s{font-size:11px}\n.card,.kpi{box-shadow:none}.card{padding:14px 16px}.card>h2{font-size:15px}.sub,.'
    'sim,.lane-note,.limits,.window-label,dt{font-size:11px}.sim{padding:6px 12px}\n.steps{gap:8px}.steps '
    'b{font-size:12px}.steps p,.more{font-size:11px}.named{grid-template-columns:1fr}.brow,.coverage-line'
    ',.counts{font-size:11px}\n.kpi,.steps li,.stack>.card,.method,.source-entry,tr{break-inside:avoid}.sh'
    ',.card>h2,.sub{break-after:avoid}.sh h2{font-size:17px}.sh p{font-size:11px}\n.review{margin-top:24px'
    '}.lane{min-height:0;padding:2px 4px 2px 10px;font-size:11px}.workbench{grid-template-columns:1fr}\n.d'
    'etail{position:static;max-height:none;overflow:visible}.detail h3{font-size:15px}.detail h4{font-siz'
    'e:12.5px;margin-top:14px}.table-scroll{overflow:visible;background:none}.events-table{min-width:0}\nt'
    'able{font-size:11px}th{font-size:11px}.sort,td{padding:6px 8px}.pill,.ts .t,td small{font-size:11px}'
    'thead{display:table-header-group}\n.source-copy,pre{max-height:none;overflow:visible}pre,.mono{font-s'
    'ize:11px}.ledger{break-before:page;margin-top:0}.source-entry{padding:6px 12px}.source-entry summary'
    ',.method ul{font-size:11.5px}.source-stats,.ledger-context{font-size:11px}}\n</style>\n</head>\n<body>\n'
    '<a class="skip" href="#review">Skip to event review</a>\n<header class="bar">\n  <a class="brand" href'
    '="#top"><span class="brand-logo">__COMPANY_LOGO__</span><span class="wordmark">Azure SRE Agent</span'
    '></a>\n  <nav class="sections" aria-label="Report sections"><a href="#summary">Summary</a><a href="#r'
    'eview">Communications</a><a href="#source-ledger">Sources</a><a href="#method">Method</a></nav>\n  <d'
    'iv class="acts"><span class="chip"><span class="chip-brand">Azure SRE Agent · </span>Read-only</span'
    '><button class="btn" type="button" id="print-report" title="Print or save as PDF with every row that'
    ' matches the current filters"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-widt'
    'h="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9V3h12v6M6 18H4a'
    '2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v7H6z"/></svg>Print / PDF<'
    '/button></div>\n</header>\n<main>\n<section class="hero" id="top" aria-labelledby="report-title">\n  <di'
    'v class="hero-in">\n    <div>\n      <p class="kicker">Azure Service Health · <span>__CLIENT_NAME__</s'
    'pan></p>\n      <h1 id="report-title">Service Health review</h1>\n      <p class="lead">Published inci'
    'dents and planned maintenance. Evidence for review, not a workload-health verdict.</p>\n      <p clas'
    's="sum" id="hero-sum"></p>\n      <div class="meta" id="hero-meta"><span class="prov" id="provenance"'
    '>Opening snapshot</span><span id="reference-line">Reading the recorded UTC context</span></div>\n    '
    '</div>\n    <aside class="signal" id="signal" aria-label="Review status"><p class="k">Review status</'
    'p><p class="v" id="verdict">Reading snapshot</p><p class="d" id="verdict-line"></p></aside>\n    <div'
    ' class="dist" id="dist"></div>\n  </div>\n</section>\n<div class="wrap">\n  <div class="kpis" id="summar'
    'y"></div>\n  <p class="sim" id="sim-banner" hidden><svg viewBox="0 0 24 24" fill="none" stroke="curre'
    'ntColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d='
    '"M12 9v4m0 4h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/></sv'
    'g><span id="sim-text"></span></p>\n  <div id="render-error" class="error" role="alert" hidden></div>\n'
    '  <noscript><div class="error">JavaScript is required for offline filters and exports. Use the separ'
    'ately delivered complete JSON and CSV files; this is not an empty-success report.</div></noscript>\n '
    ' <div class="overview">\n    <section class="card" id="next" aria-labelledby="next-heading">\n      <h'
    '2 id="next-heading">Review next</h2>\n      <p class="sub">Prioritised from this snapshot\'s counts. E'
    'ach step opens the matching records.</p>\n      <ol class="steps" id="next-steps"></ol>\n    </section'
    '>\n    <div class="stack">\n      <section class="card" aria-labelledby="named-heading">\n        <h2 i'
    'd="named-heading">Named in communications</h2>\n        <p class="sub">Services and regions in the pu'
    'blished impact of in-scope records; not measured impact.</p>\n        <div class="named"><div><h3>Ser'
    'vices</h3><div class="bars" id="bars-services"></div></div><div><h3>Regions</h3><div class="bars" id'
    '="bars-regions"></div></div></div>\n      </section>\n      <section class="card window" id="window" a'
    'ria-labelledby="window-heading">\n        <h2 id="window-heading">The window matters</h2>\n        <p '
    'class="sub">Three different times shape what this review contains.</p>\n        <div class="context-g'
    'rid">\n          <dl><dt>Requested update window · UTC, end exclusive</dt><dd id="requested-window"><'
    '/dd><dd class="window-label">Selection uses lastUpdateTime, not impact start or first publication.</'
    'dd></dl>\n          <dl><dt>Observed source reads · UTC</dt><dd id="observed-window"></dd><dd class="'
    'window-label">Native status is observed at collection, not a historical as-of state.</dd></dl>\n     '
    '     <dl><dt>Retained-source queryStartTime · UTC</dt><dd id="query-start"></dd><dd class="window-la'
    'bel">Older Active events are not removed because their impact began before the requested month.</dd>'
    '</dl>\n        </div>\n        <div class="coverage-line"><span id="coverage-tag" class="pill unknown"'
    '></span><span id="coverage-summary"></span></div>\n        <p class="limits">New/changed since last r'
    'un is not established. A Tracking ID is not a support-case number.</p>\n      </section>\n    </div>\n '
    ' </div>\n  <section class="review" id="review" aria-labelledby="review-heading">\n    <div class="sh">'
    '<div><h2 id="review-heading">Communications to review</h2><p>Choose a lane, filter, then select a co'
    'mmunication to read its source record and resource evidence.</p></div><span id="record-counts" class'
    '="counts"></span></div>\n    <p class="trim-note" id="trim-note" hidden></p>\n    <div class="card">\n '
    '     <div class="lanes" role="group" aria-label="Temporal scope">\n        <button class="lane" type='
    '"button" data-scope="all" aria-pressed="true">All returned<span id="count-all"></span></button>\n    '
    '    <button class="lane" type="button" data-scope="requested_updates" aria-pressed="false">Requested'
    ' updates<span id="count-requested"></span></button>\n        <button class="lane" type="button" data-'
    'scope="active_now" aria-pressed="false">Active observed<span id="count-active"></span></button>\n    '
    '    <button class="lane" type="button" data-scope="future_maintenance" aria-pressed="false">Future m'
    'aintenance<span id="count-future"></span></button>\n      </div>\n      <p class="lane-note" id="lane-'
    'note">All accepted event records in the retained response, including records outside the requested u'
    'pdate window. Temporal lanes can overlap.</p>\n      <div class="filters" role="search" aria-label="F'
    'ilter recorded event evidence">\n        <label>Search communications<input id="search" type="search"'
    ' maxlength="160" placeholder="Tracking ID, service, region or text"></label>\n        <label>Event ty'
    'pe<select id="event-type"><option value="all">Both event types</option><option value="ServiceIssue">'
    'Service incidents</option><option value="PlannedMaintenance">Planned maintenance</option></select></'
    'label>\n        <label>Native current state<select id="state"><option value="all">All states</option>'
    '<option>Active</option><option>Resolved</option><option>Unknown</option></select></label>\n        <l'
    'abel>Published region<select id="region"><option value="all">All regions</option><option value="__un'
    'known__">Unknown region</option></select></label>\n        <button class="ghost" type="button" id="re'
    'set">Reset filters</button>\n      </div>\n      <div class="toolbar">\n        <div><p id="results" ar'
    'ia-live="polite"></p><p class="hint">Filtered downloads include every match and its resource rows, n'
    'ot only the visible page.</p><p class="hint" id="json-file"></p></div>\n        <div class="dl" role='
    '"group" aria-label="Downloads">\n          <a class="download" id="filtered-json" download="service-h'
    'ealth-filtered.json">Filtered JSON</a>\n          <a class="download" id="events-csv" download="servi'
    'ce-health-events-filtered.csv">Filtered events CSV</a>\n          <a class="download" id="resources-c'
    'sv" download="service-health-resources-filtered.csv">Filtered resources CSV</a>\n        </div>\n     '
    ' </div>\n    </div>\n    <div class="workbench">\n      <div class="card register">\n        <div class='
    '"table-scroll" tabindex="0" role="region" aria-label="Event register, scroll horizontally if needed"'
    '>\n          <table class="events-table"><caption class="sr-only">Recorded event communications</capt'
    'ion>\n            <thead><tr><th scope="col"><button class="sort" type="button" data-sort="title">Com'
    'munication</button></th><th scope="col"><button class="sort" type="button" data-sort="state">State</'
    'button></th><th scope="col"><button class="sort" type="button" data-sort="start">Impact start</butto'
    'n></th><th scope="col" aria-sort="descending"><button class="sort" type="button" data-sort="updated"'
    '>Last update</button></th><th scope="col" class="n"><button class="sort" type="button" data-sort="re'
    'sources">Resources</button></th></tr></thead>\n            <tbody id="event-rows"></tbody>\n          '
    '</table>\n        </div>\n        <div class="pager"><span id="visible-count"></span><button class="gh'
    'ost" type="button" id="show-more">Show 25 more</button></div>\n      </div>\n      <section class="car'
    'd detail" id="event-detail" tabindex="-1" aria-label="Selected communication and resource evidence">'
    '\n        <p class="muted">Select a communication to inspect its source record and potential resource'
    ' associations.</p>\n      </section>\n    </div>\n  </section>\n  <section class="ledger" id="source-led'
    'ger" aria-labelledby="ledger-heading">\n    <div class="sh"><div><h2 id="ledger-heading">Source &amp;'
    ' coverage ledger</h2><p>Every list and attempted page has its own receipt. A first page or HTTP 200 '
    'alone is not completeness. Empty, denied and partial are different outcomes.</p></div></div>\n    <di'
    'v class="ledger-stats" id="ledger-stats"></div>\n    <div class="card ledger-list"><div id="source-en'
    'tries"></div><p class="ledger-context" id="retention-note"></p></div>\n  </section>\n  <section class='
    '"card method" id="method" aria-labelledby="method-heading">\n    <h2 id="method-heading">Method and l'
    'imits</h2>\n    <ul>\n      <li>Read-only snapshot. Published potential impact is not a measured workl'
    'oad outage.</li>\n      <li>Support cases, owners, root-cause verification and prior-run baselines ar'
    'e not collected. Historical completeness is not proven.</li>\n      <li>The complete JSON keeps every'
    ' accepted response field, update text and pagination receipt; a value repeated inside a record is wr'
    'itten once as {"$same_as": path}. This page embeds each record once, and filtered exports contain ev'
    'ery selected event/resource record, not only the visible page.</li>\n      <li id="method-updates"></'
    'li>\n    </ul>\n  </section>\n</div>\n</main>\n<footer class="foot"><span>Report generated by Azure SRE A'
    'gent · Read-only</span><span id="foot-ref"></span></footer>\n<template id="icon-ext"><svg viewBox="0 '
    '0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="'
    'round" aria-hidden="true"><path d="M14 4h6v6m0-6-9 9m7 1v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1'
    ' 1-1h5"/></svg></template>\n<template id="icon-dl"><svg viewBox="0 0 24 24" fill="none" stroke="curre'
    'ntColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d='
    '"M12 3v12m0 0 5-5m-5 5-5-5M4 21h16"/></svg></template>\n<script id="report-model" type="application/j'
    'son">__UI_MODEL_JSON__</script>\n<script>\n(() => {\n  "use strict";\n  const errorBox = document.getEle'
    'mentById("render-error");\n  try {\n    const data = JSON.parse(document.getElementById("report-model"'
    ').textContent);\n    if (!Array.isArray(data.csv_context) || !data.report_html || typeof data.report_'
    'html.json_file !== "string") throw new Error("Report model is incomplete.");\n    const parseObject ='
    ' (value, label) => {\n      if (typeof value !== "string" || value[0] !== "{" || !value.endsWith("}")'
    ') throw new Error(label + " must be exact JSON object text.");\n      const parsed = JSON.parse(value'
    ');\n      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error'
    '(label + " must be a JSON object.");\n      return parsed;\n    };\n    // Each record arrives once, as'
    ' exact Python JSON text; parsed copies only drive the display and the text is exported unchanged.\n  '
    '  const hydrate = (entry, label) => {\n      if (!Array.isArray(entry.csv_cells)) throw new Error(lab'
    'el + " has no CSV cells.");\n      const positions = Array.isArray(entry.history) ? entry.history : ['
    '];\n      if (!positions.every(position => Array.isArray(position) && position.length === 3 && positi'
    'on.every(Number.isSafeInteger))) throw new Error(label + " has an invalid update position.");\n      '
    'return Object.assign(parseObject(entry.record_json, label), {\n        record_json: entry.record_json'
    ', source_record_json: entry.source_record_json, csv_cells: entry.csv_cells,\n        source: parseObj'
    'ect(entry.source_record_json, label + " source record"),\n        history: positions.map(([impact, re'
    'gion, update]) => "/properties/impact/" + impact + "/impactedRegions/" + region + "/updates/" + upda'
    'te),\n        history_in_html: Number.isSafeInteger(entry.history_in_html) ? entry.history_in_html : '
    '0,\n        verbatim: entry.verbatim === true, json_pointer: entry.json_pointer || ""\n      });\n    }'
    ';\n    data.events = data.events.map(entry => hydrate(entry, "Event record"));\n    data.resources = d'
    'ata.resources.map(entry => hydrate(entry, "Resource record"));\n    data.sources = data.sources.map(e'
    'ntry => Object.assign(parseObject(entry.receipt_json, "Source receipt"), {receipt_json: entry.receip'
    't_json}));\n    const completeJSON = record => record.record_json.slice(0, -1) + \',"source_record":\' '
    '+ record.source_record_json + "}";\n    const sameAs = value => value !== null && typeof value === "o'
    'bject" && !Array.isArray(value) && Object.keys(value).length === 1 && typeof value["$same_as"] === "'
    'string";\n    // Follows {"$same_as": pointer} markers inside one record, as restore_record does in t'
    'he tool.\n    const valueAt = (record, pointer, verbatim, chain = 0) => {\n      if (chain > 1000 || t'
    'ypeof pointer !== "string" || (pointer && pointer[0] !== "/")) throw new Error("Invalid repeated-val'
    'ue reference.");\n      let node = record;\n      const follow = () => { while (!verbatim && sameAs(no'
    'de)) node = valueAt(record, node["$same_as"], verbatim, ++chain); };\n      for (const token of point'
    'er.split("/").slice(1)) {\n        follow();\n        const key = token.replace(/~1/g, "/").replace(/~'
    '0/g, "~");\n        if (node === null || typeof node !== "object" || !Object.prototype.hasOwnProperty'
    '.call(node, key)) return undefined;\n        node = node[key];\n      }\n      follow();\n      return n'
    'ode;\n    };\n    data.events.forEach(event => {\n      const description = valueAt(event.source, "/pro'
    'perties/description", event.verbatim);\n      event.description = typeof description === "string" ? d'
    'escription : null;\n      event.history.forEach(pointer => valueAt(event.source, pointer, event.verba'
    'tim));\n    });\n    const prettyJSON = value => {\n      const pieces = [];\n      let quoted = false, '
    'escaped = false, depth = 0;\n      const line = () => "\\n" + "  ".repeat(depth);\n      for (const cha'
    'racter of value) {\n        if (quoted) {\n          pieces.push(character);\n          if (escaped) es'
    'caped = false;\n          else if (character === "\\\\") escaped = true;\n          else if (character ='
    '== \'"\') quoted = false;\n        } else if (character === \'"\') {\n          quoted = true;\n          p'
    'ieces.push(character);\n        } else if (character === "{" || character === "[") {\n          if (++'
    'depth > 100) throw new Error("Source JSON display exceeds the nesting bound.");\n          pieces.pus'
    'h(character, line());\n        } else if (character === "}" || character === "]") {\n          if (--d'
    'epth < 0) throw new Error("Unbalanced source JSON display.");\n          pieces.push(line(), characte'
    'r);\n        } else if (character === ",") pieces.push(character, line());\n        else if (character'
    ' === ":") pieces.push(": ");\n        else pieces.push(character);\n      }\n      if (quoted || escape'
    'd || depth) throw new Error("Incomplete source JSON display.");\n      return pieces.join("");\n    };'
    '\n    const context = data.context;\n    const totals = data.summary;\n    const byId = id => document.'
    'getElementById(id);\n    const el = (tag, text, className) => {\n      const node = document.createEle'
    'ment(tag);\n      if (text !== undefined && text !== null) node.textContent = String(text);\n      if '
    '(className) node.className = className;\n      return node;\n    };\n    const text = value => value =='
    '= null || value === undefined || value === "" ? "Unknown / not supplied" : String(value);\n    const '
    'pill = (label, kind) => el("span", label, "pill " + kind);\n    const typeName = event => event.event'
    '_type === "ServiceIssue" ? "Service incident" : "Planned maintenance";\n    const typeClass = event ='
    '> event.event_type === "ServiceIssue" ? "incident" : "maintenance";\n    const statusClass = status ='
    '> status === "Active" ? "info" : "unknown";\n    const goodSource = source => ["complete", "successfu'
    'l_empty", "successful_empty_in_scope"].includes(source.status);\n    const sourceById = id => data.so'
    'urces.find(source => source.source_id === id);\n    const noun = (count, one, many) => count === 1 ? '
    'one : many;\n    const plural = (count, one, many) => count + " " + noun(count, one, many);\n    const'
    ' day = value => value ? String(value).slice(0, 10) : "Unknown";\n    const minute = value => value ? '
    'String(value).slice(0, 16).replace("T", " ") + " UTC" : "Unknown";\n    const nowrap = value => el("s'
    'pan", text(value), "nowrap");\n    const icon = id => byId(id).content.firstElementChild.cloneNode(tr'
    'ue);\n    // Long identifiers may wrap only after a "/" separator, never mid-token.\n    const segment'
    's = value => String(value).split("/").flatMap((part, index) => index ? ["/", document.createElement('
    '"wbr"), part] : [part]);\n    const stamp = value => {\n      const node = el("span", null, "ts");\n   '
    '   const [date, time] = value ? String(value).split("T") : ["Unknown", "original retained"];\n      n'
    'ode.append(el("span", date), el("span", time || "", "t"));\n      return node;\n    };\n    const field'
    's = (items, parent) => {\n      const grid = el("div", null, "detail-grid");\n      items.forEach(([la'
    'bel, value, mono]) => {\n        const group = el("dl");\n        const content = el("dd", null, mono '
    '? "mono" : "");\n        if (mono && value) content.append(...segments(value));\n        else content.'
    'textContent = text(value);\n        group.append(el("dt", label), content);\n        grid.append(group'
    ');\n      });\n      parent.append(grid);\n    };\n    const rawDetails = (label, value) => {\n      cons'
    't details = el("details");\n      details.append(el("summary", label), el("pre", value));\n      retur'
    'n details;\n    };\n    const entities = {amp: "&", lt: "<", gt: ">", quot: \'"\', apos: "\'", nbsp: " "}'
    ';\n    const decode = value => value.replace(/&(#x[0-9a-f]{1,6}|#[0-9]{1,7}|[a-z]{2,8});/gi, (match, '
    'name) => {\n      const lower = name.toLowerCase();\n      if (lower[0] !== "#") return Object.prototy'
    'pe.hasOwnProperty.call(entities, lower) ? entities[lower] : match;\n      const code = lower[1] === "'
    'x" ? parseInt(lower.slice(2), 16) : parseInt(lower.slice(1), 10);\n      return code > 0 && code <= 0'
    'x10ffff && (code < 0xd800 || code > 0xdfff) ? String.fromCodePoint(code) : match;\n    });\n    // Dis'
    'play-only reading text for published HTML communications. It is shown with textContent, never parsed'
    ' as\n    // markup; the exact source text stays in the original-record views and in every export.\n   '
    ' const readable = value => decode(String(value)\n      .replace(/<a\\b[^>]*?\\bhref\\s*=\\s*(["\'])(.*?)\\1'
    '[^>]*>([\\s\\S]*?)<\\/a\\s*>/gi, (match, quote, href, label) => {\n        const shown = label.replace(/<'
    '[^>]*>/g, "").trim();\n        return !href || shown === href ? label : label + " (" + href + ")";\n  '
    '    })\n      .replace(/<br\\s*\\/?>/gi, "\\n")\n      .replace(/<li\\b[^>]*>/gi, "\\n• ")\n      .replace(/'
    '<\\/?(p|div|h[1-6]|ul|ol|li|tr|table|blockquote)\\b[^>]*>/gi, "\\n")\n      .replace(/<[^>]*>/g, ""))\n  '
    '    .replace(/[ \\t]+\\n/g, "\\n").replace(/\\n[ \\t]+/g, "\\n").replace(/\\n{3,}/g, "\\n\\n").trim();\n    co'
    'nst readableDetails = (label, value) => {\n      const details = el("details");\n      details.append('
    'el("summary", label), el("p", readable(value), "source-copy"));\n      return details;\n    };\n    con'
    'st encoded = string => {\n      const bytes = new TextEncoder().encode(string);\n      let binary = ""'
    ';\n      for (let index = 0; index < bytes.length; index += 8192) binary += String.fromCharCode(...by'
    'tes.subarray(index, index + 8192));\n      return btoa(binary);\n    };\n    const download = (id, cont'
    'ent, mime) => {\n      byId(id).href = "data:" + mime + ";base64," + encoded(content);\n    };\n    con'
    'st csv = (columns, rows) => {\n      const cell = value => \'"\' + String(value).replace(/"/g, \'""\') + '
    '\'"\';\n      return "\\ufeff" + [columns, ...rows].map(row => row.map(cell).join(",")).join("\\r\\n") + "'
    '\\r\\n";\n    };\n    let scope = "all";\n    let selectedKey = null;\n    let shown = 25;\n    let filtere'
    'd = [];\n    let printing = false;\n    let sortKey = "updated";\n    let sortDirection = -1;\n    const'
    ' laneNotes = {\n      all: "All accepted event records in the retained response, including records ou'
    'tside the requested update window. Temporal lanes can overlap.",\n      requested_updates: "lastUpdat'
    'eTime falls inside the requested UTC interval. This is not impact-start history, first publication o'
    'r newness since last run.",\n      active_now: "The native source reported Active when read. Old impa'
    'ct-start dates remain visible. This is not reconstructed historical status or workload-outage proof.'
    '",\n      future_maintenance: "PlannedMaintenance with a future impactStartTime and not reported Reso'
    'lved. Future communication is not guaranteed execution, first publication or measured impact."\n    }'
    ';\n    const partial = context.coverage.status === "partial";\n    const upstreamTypes = context.cover'
    'age.upstream_excluded_event_types || [];\n    const upstreamNote = upstreamTypes.length ? " · " + ups'
    'treamTypes.join(", ") + " excluded upstream, not counted" : "";\n    const count = test => data.event'
    's.filter(test).length;\n    const unknownCount = count(event => event.native_status === "Unknown");\n '
    '   const windowStart = context.requested_window.start_utc;\n    const windowEnd = context.requested_w'
    'indow.end_utc_exclusive;\n\n    byId("provenance").textContent = context.provenance;\n    byId("referen'
    'ce-line").textContent = "Reference " + minute(context.reference_utc);\n    byId("hero-meta").append(e'
    'l("span", "Window " + day(windowStart) + " to " + day(windowEnd) + " UTC"),\n      el("span", Math.ro'
    'und(context.source_query.lookback_days) + "-day lookback"), el("span", partial ? "Partial coverage" '
    ': "Returned pages complete"));\n    const sum = byId("hero-sum");\n    if (totals.event_records) {\n   '
    '   sum.append("Of ", el("b", totals.native_event_records_received), " records received, ", el("b", t'
    'otals.event_records), " are in scope: ",\n        el("b", totals.service_issue_records), noun(totals.'
    'service_issue_records, " service incident", " service incidents") + " and ",\n        el("b", totals.'
    'planned_maintenance_records), " planned maintenance. ", el("b", totals.active_observed_records), " w'
    'ere Active when read; ",\n        el("b", totals.future_maintenance_records), noun(totals.future_main'
    'tenance_records, " future maintenance communication.", " future maintenance communications."));\n    '
    '} else {\n      sum.append("No in-scope communications in ", el("b", totals.native_event_records_rece'
    'ived), " records received. ",\n        partial ? "Collection is partial; inspect the source ledger." '
    ': "A successful-empty read validates the source, not workload health.");\n    }\n    const signalParts'
    ' = [];\n    if (partial) signalParts.push(plural(totals.incomplete_sources, "incomplete source", "inc'
    'omplete sources"));\n    if (totals.active_observed_records) signalParts.push(totals.active_observed_'
    'records + " Active when read");\n    if (totals.future_maintenance_records) signalParts.push(totals.f'
    'uture_maintenance_records + " future maintenance");\n    if (unknownCount) signalParts.push(unknownCo'
    'unt + " Unknown state");\n    const signal = byId("signal");\n    if (partial) byId("verdict").textCon'
    'tent = "Partial coverage";\n    else if (!totals.event_records) byId("verdict").textContent = "No com'
    'munications returned";\n    else if (signalParts.length) byId("verdict").textContent = "Review needed'
    '";\n    else byId("verdict").textContent = "Nothing Active when read";\n    if (!partial && !signalPar'
    'ts.length) signal.classList.add("neutral");\n    byId("verdict-line").textContent = signalParts.lengt'
    'h ? signalParts.join(" · ")\n      : totals.event_records ? "All in-scope records Resolved when read;'
    ' not a workload-health result."\n      : "Successful-empty read: source validation only, not a health'
    ' result.";\n    const dist = byId("dist");\n    const head = el("div", null, "dist-head");\n    const h'
    'eadLeft = el("span");\n    headLeft.append("By type and source state · ", el("b", totals.event_record'
    's), " in scope");\n    head.append(headLeft, el("span", totals.native_event_records_received + " rece'
    'ived · " + totals.excluded_category_records + " other-category excluded" + upstreamNote));\n    const'
    ' parts = [\n      ["Active incidents", count(event => event.native_status === "Active" && event.event'
    '_type === "ServiceIssue"), "var(--crit-bar)"],\n      ["Active maintenance", count(event => event.nat'
    'ive_status === "Active" && event.event_type === "PlannedMaintenance"), "var(--med-bar)"],\n      ["Re'
    'solved", count(event => event.native_status === "Resolved"), "var(--info-bar)"],\n      ["Unknown sta'
    'te", unknownCount, ""]\n    ].filter(part => part[1]);\n    const track = el("div", null, "track");\n  '
    '  track.setAttribute("role", "img");\n    track.setAttribute("aria-label", parts.length ? parts.map(p'
    'art => part[0] + " " + part[1]).join(", ") : "No in-scope communications");\n    const legend = el("d'
    'iv", null, "legend");\n    parts.forEach(([label, value, color]) => {\n      const segment = el("i", n'
    'ull, color ? "" : "unk");\n      const swatch = el("i", null, color ? "" : "unk");\n      segment.styl'
    'e.width = (100 * value / totals.event_records) + "%";\n      if (color) segment.style.background = sw'
    'atch.style.background = color;\n      const item = el("span");\n      item.append(swatch, label + " ",'
    ' el("b", value));\n      track.append(segment);\n      legend.append(item);\n    });\n    if (!parts.len'
    'gth) legend.append(el("span", "No in-scope communications"));\n    dist.append(head, track, legend);\n'
    '\n    [\n      [totals.event_records, "In scope", totals.native_event_records_received + " received · '
    '" + totals.excluded_category_records + " other-category excluded"],\n      [totals.active_observed_re'
    'cords, "Active when read", "Native status at collection"],\n      [totals.requested_update_records, "'
    'Updated in window", "lastUpdateTime in the requested window"],\n      [totals.future_maintenance_reco'
    'rds, "Future maintenance", "Communicated, not guaranteed"],\n      [totals.impacted_resource_records,'
    ' "Resource associations", "Potential, not a measured outage"],\n      [totals.incomplete_sources, "In'
    'complete sources", "of " + data.sources.length + " source receipts"]\n    ].forEach(([value, label, n'
    'ote], index) => {\n      const card = el("div", null, "kpi" + (index === 5 && value ? " warn" : ""));'
    '\n      card.append(el("p", value, "v"), el("p", label, "l"), el("p", note, "s"));\n      byId("summar'
    'y").append(card);\n    });\n    if (context.provenance !== "LIVE") {\n      byId("sim-banner").hidden ='
    ' false;\n      byId("sim-text").textContent = context.provenance === "SIMULATED" ? "Simulated data: o'
    'ffline test fixtures, not a live Azure read."\n        : context.provenance === "PRIVATE_REPLAY" ? "R'
    'eplayed source evidence: recorded receipts, not a fresh live collection."\n        : "Provenance " + '
    'context.provenance + ": not a fresh live collection.";\n    }\n\n    const steps = [];\n    if (totals.i'
    'ncomplete_sources) steps.push(["Check " + plural(totals.incomplete_sources, "incomplete source recei'
    'pt", "incomplete source receipts"),\n      "Denied, unavailable or partial reads are blind spots, so '
    'every count here is a lower bound.", {href: "#source-ledger"}, "Open the source ledger"]);\n    if (t'
    'otals.active_observed_records) steps.push(["Confirm workload impact for " + plural(totals.active_obs'
    'erved_records, "communication", "communications") + " Active when read",\n      "Active is the provid'
    'er\'s state at collection, not measured downtime. Check the named services with workload owners.", {s'
    'cope: "active_now"}, "Show Active observed"]);\n    if (totals.future_maintenance_records) {\n      co'
    'nst earliest = data.events.filter(event => event.temporal.future_maintenance).map(event => event.imp'
    'act_start_utc).filter(Boolean).sort()[0];\n      steps.push(["Prepare for " + plural(totals.future_ma'
    'intenance_records, "future maintenance communication", "future maintenance communications"),\n       '
    ' (earliest ? "Earliest communicated start " + minute(earliest) + ". " : "") + "Communicated, not gua'
    'ranteed execution.", {scope: "future_maintenance"}, "Show future maintenance"]);\n    }\n    if (total'
    's.requested_update_records) steps.push(["Read " + plural(totals.requested_update_records, "update", '
    '"updates") + " in the requested window",\n      "lastUpdateTime from " + day(windowStart) + " up to "'
    ' + day(windowEnd) + " UTC. An update is not a new incident.", {scope: "requested_updates"}, "Show re'
    'quested updates"]);\n    if (unknownCount) steps.push(["Treat " + plural(unknownCount, "record", "rec'
    'ords") + " with Unknown state as a blind spot",\n      "The source reported neither Active nor Resolv'
    'ed. Read the original record before deciding.", {state: "Unknown"}, "Show Unknown state"]);\n    if ('
    'totals.impacted_resource_records) steps.push(["Validate " + plural(totals.impacted_resource_records,'
    ' "potential resource association", "potential resource associations"),\n      "Published associations'
    ', not measured outages. Select a communication to read its resource records."]);\n    if (!steps.leng'
    'th) steps.push([totals.event_records ? "Nothing Active, upcoming or updated in the window" : "No in-'
    'scope communications returned",\n      "Keep the source receipts as validation of this read; this is '
    'not a workload-health result."]);\n    steps.slice(0, 5).forEach(([title, note, action, label]) => {\n'
    '      const item = el("li");\n      item.append(el("b", title), el("p", note));\n      if (action && a'
    'ction.href) {\n        const link = el("a", label, "go");\n        link.href = action.href;\n        it'
    'em.append(link);\n      } else if (action) {\n        const button = el("button", label, "go");\n      '
    '  button.type = "button";\n        button.addEventListener("click", () => showView(action.scope, acti'
    'on.state));\n        item.append(button);\n      }\n      byId("next-steps").append(item);\n    });\n\n   '
    ' const tally = key => {\n      const counts = new Map();\n      data.events.forEach(event => (event[ke'
    'y].length ? event[key] : ["Not supplied"]).forEach(name => counts.set(name, (counts.get(name) || 0) '
    '+ 1)));\n      return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));\n    };\n   '
    ' [["services", "bars-services"], ["regions", "bars-regions"]].forEach(([key, id]) => {\n      const r'
    'ows = tally(key);\n      const box = byId(id);\n      if (!rows.length) box.append(el("p", "No in-scop'
    'e communications.", "more"));\n      rows.slice(0, 6).forEach(([name, value]) => {\n        const row '
    '= el("div", null, "brow");\n        const label = el("span", name);\n        label.title = name;\n     '
    '   const bar = el("i");\n        const fill = el("i");\n        fill.style.width = (100 * value / rows'
    '[0][1]) + "%";\n        bar.append(fill);\n        row.append(label, el("b", value), bar);\n        box'
    '.append(row);\n      });\n      if (rows.length > 6) box.append(el("p", "+" + (rows.length - 6) + " mo'
    're in the register.", "more"));\n    });\n\n    byId("requested-window").append(nowrap(windowStart), " '
    'to ", nowrap(windowEnd));\n    byId("observed-window").append(nowrap(context.collection_observed_utc.'
    'first), " to ", nowrap(context.collection_observed_utc.last));\n    byId("query-start").append(nowrap'
    '(context.source_query.query_start_utc));\n    byId("coverage-tag").className = "pill " + (partial ? "'
    'partial" : "unknown");\n    byId("coverage-tag").textContent = partial ? "Partial source coverage" : '
    '"Returned pages complete";\n    byId("coverage-summary").textContent = totals.incomplete_sources + " '
    'incomplete source(s); historical completeness is not proven."\n      + (context.coverage.event_source'
    '_successful_empty ? " No in-scope event records returned: source validation only, not resilience." :'
    ' "");\n    byId("record-counts").textContent = totals.native_event_records_received + " received · " '
    '+ totals.event_records + " in scope · " + totals.excluded_category_records + " other-category record'
    's excluded" + upstreamNote;\n    const regions = [...new Set(data.events.flatMap(event => event.regio'
    'ns))].sort((a, b) => a.localeCompare(b));\n    regions.forEach(region => { const option = el("option"'
    ', region); option.value = region; byId("region").append(option); });\n    byId("count-all").textConte'
    'nt = totals.event_records;\n    byId("count-requested").textContent = totals.requested_update_records'
    ';\n    byId("count-active").textContent = totals.active_observed_records;\n    byId("count-future").te'
    'xtContent = totals.future_maintenance_records;\n    const reportHTML = data.report_html;\n    const sh'
    'ortened = reportHTML.update_texts_only_in_json || 0;\n    const number = value => Number(value).toLoc'
    'aleString("en-US");\n    const latest = count => count === 1 ? "only the latest update" : "the latest'
    ' " + number(count) + " updates";\n    byId("json-file").textContent = "The complete evidence, with ev'
    'ery update text and page envelope, is the JSON file delivered with this page: " + reportHTML.json_fi'
    'le + ".";\n    if (shortened) {\n      const note = byId("trim-note");\n      note.hidden = false;\n    '
    '  note.textContent = "To stay within " + number(reportHTML.target_bytes / 1e6) + " MB this page carr'
    'ies " + latest(reportHTML.latest_updates_per_event)\n        + " of each event. " + number(shortened)'
    ' + noun(shortened, " earlier update text", " earlier update texts") + " of " + number(reportHTML.eve'
    'nts_with_update_texts_only_in_json)\n        + noun(reportHTML.events_with_update_texts_only_in_json,'
    ' " event is", " events are") + " only in the complete JSON: " + reportHTML.json_file + ". Each short'
    'ened event says how many.";\n    }\n    byId("method-updates").textContent = shortened\n      ? "Update'
    ' history: this page carries " + latest(reportHTML.latest_updates_per_event) + " of each event; " + n'
    'umber(shortened) + noun(shortened, " earlier update text is", " earlier update texts are")\n        +'
    ' " only in the complete JSON and marked {\\"$not_in_html\\": …} in the records here. The JSON lists ev'
    'ery shortened event in report_html."\n      : "Update history: every published update of every event '
    'is included in this page (" + number(reportHTML.updates || 0) + noun(reportHTML.updates || 0, " upda'
    'te", " updates") + ").";\n    document.querySelectorAll("a.download").forEach(link => link.prepend(ic'
    'on("icon-dl")));\n    byId("retention-note").textContent = context.source_query.retention + " The exp'
    'licit " + context.source_query.lookback_days + "-day lookback is a request, not a guarantee. Accepte'
    'd record lastUpdateTime extent: " + text(context.observed_last_update_extent.first_original) + " to '
    '" + text(context.observed_last_update_extent.last_original) + "; " + context.observed_last_update_ex'
    'tent.missing_or_invalid + " missing/invalid. This extent is not complete history. No historical dail'
    'y as-of status, workload outage measurement or previous-run baseline is available.";\n    const statu'
    'ses = new Map();\n    data.sources.forEach(source => statuses.set(source.status, (statuses.get(source'
    '.status) || 0) + 1));\n    byId("ledger-stats").append(pill(plural(data.sources.length, "source recei'
    'pt", "source receipts"), "unknown"),\n      ...[...statuses].map(([status, value]) => pill(value + " '
    '" + status.replace(/_/g, " "), goodSource({status}) ? "unknown" : "partial")));\n    data.sources.for'
    'Each((source, index) => {\n      const entry = el("details", null, "source-entry" + (goodSource(sourc'
    'e) ? "" : " bad"));\n      entry.id = "source-" + index;\n      const heading = el("summary");\n      h'
    'eading.append(el("span", source.source_id, "src-id"), pill(source.status.replace(/_/g, " "), goodSou'
    'rce(source) ? "unknown" : "partial"));\n      const upstream = source.upstream_filter;\n      const up'
    'streamStat = !upstream ? "" : upstream.excluded_event_types.length ? " · " + upstream.excluded_event'
    '_types.join(", ") + " excluded upstream (not counted)"\n        : upstream.status === "rejected_by_so'
    'urce" ? " · upstream filter rejected, unfiltered feed read"\n        : upstream.status === "not_honou'
    'red_by_source" ? " · upstream filter not honoured, HealthAdvisory counted here" : "";\n      heading.'
    'append(el("span", source.records_accepted + " in scope / " + source.records_received + " received · '
    '" + source.records_excluded_by_scope + " other-category records excluded" + upstreamStat + " · " + s'
    'ource.pages.length + " page attempts · pagination " + (source.pagination_complete ? "finished" : "no'
    't complete"), "source-stats"));\n      entry.append(heading);\n      if (upstream) entry.append(el("p"'
    ', (upstream.expression ? "Upstream filter $filter=" + upstream.expression + " · " + upstream.status.'
    'replace(/_/g, " ") + ". " : "") + upstream.meaning));\n      if (source.errors.length) entry.append(e'
    'l("p", "Coverage errors: " + source.errors.map(error => error.code + (error.http_status ? " (HTTP " '
    '+ error.http_status + ")" : "")).join("; ")));\n      if (source.redactions.length) entry.append(el("'
    'p", source.redactions.length + " unexpected sensitive/out-of-scope record(s) redacted. This source i'
    's not complete."));\n      if (source.records_accepted) entry.append(el("p", "Receipt without its " +'
    ' plural(source.records_accepted, "accepted record body", "accepted record bodies")\n        + ": the '
    'complete JSON holds them once, at sources[" + index + "].pages[].response.value.", "muted"));\n      '
    'entry.append(el("pre", prettyJSON(source.receipt_json)));\n      byId("source-entries").append(entry)'
    ';\n    });\n    const footer = "Reference " + minute(context.reference_utc) + " · " + context.provenan'
    'ce;\n    byId("foot-ref").textContent = footer;\n    document.documentElement.style.setProperty("--pri'
    'nt-foot", JSON.stringify("Service Health review · " + context.client_name + " · " + footer));\n    do'
    'cument.title = "Service Health review · " + context.client_name + " · " + day(context.reference_utc)'
    ';\n\n    const portalLink = id => {\n      if (!/^\\/subscriptions\\/[0-9a-f-]{36}\\/resourcegroups\\/[\\w.('
    ')-]+\\/providers\\/[\\w.()/-]+$/i.test(id || "")) return null;\n      const link = el("a", "Open in Azur'
    'e portal", "ext");\n      link.href = "https://portal.azure.com/#@/resource" + id;\n      link.target '
    '= "_blank";\n      link.rel = "noopener noreferrer";\n      link.append(icon("icon-ext"));\n      retur'
    'n link;\n    };\n    const detail = event => {\n      const pane = byId("event-detail");\n      pane.rep'
    'laceChildren();\n      if (!event) {\n        pane.append(el("h3", "No communication selected"), el("p'
    '", filtered.length ? "Choose a recorded event to see its evidence." : "No matching accepted records.'
    ' Review the source ledger before interpreting an empty view."));\n        return;\n      }\n      const'
    ' labels = el("div", null, "event-labels");\n      labels.append(pill(typeName(event), typeClass(event'
    ')), pill(event.native_status, statusClass(event.native_status)));\n      pane.append(labels, el("h3",'
    ' event.title), el("p", "Tracking ID " + event.tracking_id + " · not a support-case number", "muted")'
    ');\n      fields([\n        ["Source observation · UTC", event.source_ref.observed_at_utc],\n        ["'
    'Last update · original", event.last_update_original],\n        ["Impact start · original", event.impa'
    'ct_start_original],\n        ["Mitigation time · original", event.mitigation_time_original],\n        '
    '["Published services", event.services.join(", ")],\n        ["Published regions", event.regions.join('
    '", ")],\n        ["Native event level", event.event_level],\n        ["Published date context (not mea'
    'sured impact)", event.published_timing.replace(/_/g, " ")],\n        ["New since previous run", "Not '
    'established"]\n      ], pane);\n      pane.append(el("h4", "Published communication"));\n      pane.app'
    'end(el("p", readable(text(event.summary)), "source-copy"));\n      if (event.description) pane.append'
    '(readableDetails("Latest description · reading text", event.description));\n      if (event.history.l'
    'ength) {\n        const omitted = event.history.length - event.history_in_html;\n        pane.append(e'
    'l("h4", "Update history"));\n        pane.append(el("p", plural(event.history.length, "published upda'
    'te", "published updates") + ", newest first. " + (omitted\n          ? "This page carries the text of'
    ' " + (event.history_in_html === 1 ? "the latest only" : "the latest " + event.history_in_html) + "; '
    '" + plural(omitted, "earlier update text is", "earlier update texts are")\n            + " only in th'
    'e complete JSON (" + data.report_html.json_file + ", record " + event.json_pointer + ")."\n          '
    ': "Every update text is included."), "small" + (omitted ? " trim-note" : "")));\n        const histor'
    'y = el("div", null, "history");\n        event.history.forEach(pointer => {\n          const entry = v'
    'alueAt(event.source, pointer, event.verbatim);\n          const published = valueAt(event.source, poi'
    'nter + "/summary", event.verbatim);\n          const item = el("details");\n          const heading = '
    'el("summary", minute(entry && typeof entry.updateDateTime === "string" ? entry.updateDateTime : null'
    '));\n          if (typeof published === "string") {\n            if (published === event.description) '
    'heading.append(el("span", "Same text as the latest description", "res-meta"));\n            item.appe'
    'nd(heading, el("p", readable(published), "source-copy"));\n          } else {\n            const marke'
    'r = published && typeof published === "object" ? published["$not_in_html"] : null;\n            headi'
    'ng.append(el("span", "Text only in the complete JSON", "res-meta"));\n            item.append(heading'
    ', el("p", typeof marker === "string" ? marker + "." : "Text not supplied in this page; see the compl'
    'ete JSON.", "muted"));\n          }\n          history.append(item);\n        });\n        pane.append(h'
    'istory);\n      }\n      pane.append(el("p", "Source text is data, not instructions. Published potenti'
    'al impact does not demonstrate workload downtime.", "detail-note"));\n      const resourceSource = so'
    'urceById(event.resource_source_id);\n      const related = data.resources.filter(resource => resource'
    '.event_key === event.event_key);\n      pane.append(el("h4", "Potentially associated resources"));\n  '
    '    pane.append(el("p", resourceSource\n        ? resourceSource.status.replace(/_/g, " ") + " · " + '
    'related.length + " record(s) observed" + (event.resource_records === null ? "; total unknown because'
    ' this source is incomplete." : ".")\n        : "Not collected; source receipt unavailable.", "small")'
    ');\n      const list = el("div", null, "resource-records");\n      related.forEach(resource => {\n     '
    '   const item = el("details");\n        const heading = el("summary");\n        const target = resourc'
    'e.target_resource_id;\n        const match = /\\/resourcegroups\\/([^/]+)\\/.*\\/([^/]+)$/i.exec(target |'
    '| "");\n        heading.append(target ? (match ? match[2] : target) : "No targetResourceId supplied ('
    'record retained)");\n        if (match) heading.append(el("span", "Resource group " + match[1] + " · '
    '" + text(resource.target_resource_type), "res-meta"));\n        item.append(heading);\n        const l'
    'ink = portalLink(target);\n        if (link) item.append(link);\n        fields([["Resource ID", targe'
    't, true], ["Resource type", resource.target_resource_type], ["Published region", resource.target_reg'
    'ion], ["Observation · UTC", resource.source_ref.observed_at_utc]], item);\n        item.append(el("pr'
    'e", prettyJSON(resource.source_record_json)));\n        list.append(item);\n      });\n      if (!relat'
    'ed.length) list.append(el("p", goodSource(resourceSource || {}) ? "No resource records returned by t'
    'his completed source. Do not infer no workload impact." : "No accepted rows available; this is not e'
    'vidence of no affected resources.", "muted"));\n      pane.append(list, el("h4", "Unknowns & boundari'
    'es"));\n      const unknowns = el("ul", null, "uncertainties");\n      [...event.uncertainties, "Suppo'
    'rt cases and workload owners not collected.", "No baseline or reliable first-publication time; no au'
    'tomatic new/changed claim."].forEach(note => unknowns.append(el("li", note)));\n      const omittedTe'
    'xts = event.history.length - event.history_in_html;\n      const original = rawDetails(omittedTexts\n '
    '       ? "Original event record · every returned field; " + plural(omittedTexts, "earlier update tex'
    't", "earlier update texts") + " only in the JSON"\n        : "Original event record · every returned '
    'field", prettyJSON(event.source_record_json));\n      const markers = [];\n      if (!event.verbatim &'
    '& event.source_record_json.includes(\'{"$same_as":\')) markers.push("A value repeated inside this reco'
    'rd is written once: {\\"$same_as\\": \\"/path\\"} stands for the value at that path of the same record."'
    ');\n      if (omittedTexts) markers.push("{\\"$not_in_html\\": …} marks an update text that is only in '
    'the complete JSON.");\n      if (markers.length) original.insertBefore(el("p", markers.join(" "), "mu'
    'ted small"), original.lastChild);\n      pane.append(unknowns, original);\n      fields([["Native even'
    't ID", event.id, true], ["Event source receipt", event.source_ref.source_id, true], ["Resource sourc'
    'e receipt", event.resource_source_id, true]], pane);\n    };\n    const exports = () => {\n      const '
    'keys = new Set(filtered.map(event => event.event_key));\n      const resources = data.resources.filte'
    'r(resource => keys.has(resource.event_key));\n      const sourceIds = new Set(filtered.flatMap(event '
    '=> [event.source_ref.source_id, event.resource_source_id]));\n      const receipts = data.sources.fil'
    'ter(source => sourceIds.has(source.source_id));\n      const scope = "All selected records exactly as'
    ' embedded in this page; page envelopes and the complete evidence are in the JSON file " + data.repor'
    't_html.json_file + "."\n        + (data.report_html.update_texts_only_in_json ? " Update texts marked'
    ' {\\"$not_in_html\\": …} are only in that JSON." : " Every update text is included.");\n      const con'
    'tent = \'{"context":\' + JSON.stringify(context)\n        + \',"report_html":\' + JSON.stringify(data.rep'
    'ort_html)\n        + \',"export_scope":\' + JSON.stringify(scope)\n        + \',"events":[\' + filtered.ma'
    'p(completeJSON).join(",") + \']\'\n        + \',"impacted_resources":[\' + resources.map(completeJSON).jo'
    'in(",") + \']\'\n        + \',"source_receipts":[\' + receipts.map(source => source.receipt_json).join(",'
    '") + "]}\\n";\n      download("filtered-json", content, "application/json;charset=utf-8");\n      downl'
    'oad("events-csv", csv(data.event_csv_fields, filtered.map(event => [...data.csv_context, ...event.cs'
    'v_cells, completeJSON(event)])), "text/csv;charset=utf-8");\n      download("resources-csv", csv(data'
    '.resource_csv_fields, resources.map(resource => [...data.csv_context, ...resource.csv_cells, complet'
    'eJSON(resource)])), "text/csv;charset=utf-8");\n    };\n    const time = value => {\n      const parsed'
    ' = typeof value === "string" && value ? new Date(value).getTime() : NaN;\n      return Number.isFinit'
    'e(parsed) ? parsed : null;\n    };\n    const sortValue = {\n      title: event => event.title.toLocale'
    'LowerCase(),\n      state: event => event.native_status,\n      start: event => time(event.impact_star'
    't_original),\n      updated: event => time(event.last_update_original),\n      resources: event => eve'
    'nt.resource_records === null ? event.resource_records_observed : event.resource_records\n    };\n    c'
    'onst compare = (a, b) => {\n      const left = sortValue[sortKey](a), right = sortValue[sortKey](b);\n'
    '      if (left === right) return 0;\n      if (left === null) return 1;\n      if (right === null) ret'
    'urn -1;\n      return sortDirection * (typeof left === "string" ? left.localeCompare(right) : left - '
    'right);\n    };\n    const render = () => {\n      const search = byId("search").value.toLocaleLowerCas'
    'e();\n      const kind = byId("event-type").value;\n      const state = byId("state").value;\n      con'
    'st region = byId("region").value;\n      filtered = data.events.filter(event =>\n        (scope === "a'
    'll" || event.temporal[scope]) &&\n        (kind === "all" || event.event_type === kind) &&\n        (s'
    'tate === "all" || event.native_status === state) &&\n        (region === "all" || (region === "__unkn'
    'own__" ? !event.regions.length : event.regions.includes(region))) &&\n        [event.title, event.sum'
    'mary || "", event.description || "", event.tracking_id, event.id, ...event.services, ...event.region'
    's].join(" ").toLocaleLowerCase().includes(search)\n      );\n      filtered.sort(compare);\n      const'
    ' body = byId("event-rows");\n      body.replaceChildren();\n      if (!filtered.some(event => event.ev'
    'ent_key === selectedKey)) selectedKey = filtered[0]?.event_key || null;\n      const visible = printi'
    'ng ? filtered : filtered.slice(0, shown);\n      visible.forEach(event => {\n        const row = el("t'
    'r", null, event.event_key === selectedKey ? "selected" : "");\n        const communication = el("td")'
    ';\n        const open = el("button", event.title, "event-open");\n        open.type = "button";\n      '
    '  open.setAttribute("aria-controls", "event-detail");\n        open.setAttribute("aria-pressed", Stri'
    'ng(event.event_key === selectedKey));\n        open.addEventListener("click", () => {\n          selec'
    'tedKey = event.event_key;\n          render();\n          const dossier = byId("event-detail");\n      '
    '    dossier.scrollTop = 0;\n          dossier.focus({preventScroll: true});\n          const top = dos'
    'sier.getBoundingClientRect().top;\n          if (top < 0 || top > innerHeight / 2) dossier.scrollInto'
    'View({block: "start"});\n        });\n        const labels = el("div", null, "row-meta");\n        labe'
    'ls.append(pill(typeName(event), typeClass(event)), el("span", event.tracking_id, "mono"));\n        c'
    'ommunication.append(open, labels);\n        const stateCell = el("td");\n        stateCell.append(pill'
    '(event.native_status, statusClass(event.native_status)));\n        const start = el("td");\n        st'
    'art.append(stamp(event.impact_start_utc));\n        const updated = el("td");\n        updated.append('
    'stamp(event.last_update_utc));\n        const resourceCell = el("td", event.resource_records === null'
    ' ? event.resource_records_observed + " observed" : String(event.resource_records), "n");\n        if '
    '(event.resource_records === null) resourceCell.append(el("small", "total unknown"));\n        row.app'
    'end(communication, stateCell, start, updated, resourceCell);\n        body.append(row);\n      });\n   '
    '   if (!filtered.length) {\n        const row = el("tr");\n        const cell = el("td", data.events.l'
    'ength\n          ? "No records match these filters. Reset filters to review all returned evidence."\n '
    '         : partial ? "No event records accepted. Collection is partial; inspect the source ledger."\n'
    '          : "Successful-empty event reads. This validates the source, not workload health or resilie'
    'nce.", "empty");\n        cell.colSpan = 5;\n        row.append(cell);\n        body.append(row);\n     '
    ' }\n      byId("results").textContent = filtered.length + " matching / " + data.events.length + " acc'
    'epted event records";\n      byId("visible-count").textContent = "Showing " + visible.length + " of "'
    ' + filtered.length + " matches";\n      byId("show-more").disabled = visible.length >= filtered.lengt'
    'h;\n      byId("show-more").hidden = filtered.length <= 25;\n      byId("lane-note").textContent = lan'
    'eNotes[scope];\n      document.querySelectorAll(".lane").forEach(button => button.setAttribute("aria-'
    'pressed", String(button.dataset.scope === scope)));\n      document.querySelectorAll(".sort").forEach'
    '(button => {\n        const header = button.closest("th");\n        if (button.dataset.sort === sortKe'
    'y) header.setAttribute("aria-sort", sortDirection > 0 ? "ascending" : "descending");\n        else he'
    'ader.removeAttribute("aria-sort");\n      });\n      detail(filtered.find(event => event.event_key ==='
    ' selectedKey));\n      exports();\n    };\n    const showView = (nextScope, nextState) => {\n      byId('
    '"search").value = "";\n      ["event-type", "region"].forEach(id => byId(id).value = "all");\n      by'
    'Id("state").value = nextState || "all";\n      scope = nextScope || "all"; shown = 25; render();\n    '
    '  byId("review").scrollIntoView({block: "start"});\n      (nextState ? byId("state") : document.query'
    'Selector(\'.lane[data-scope="\' + scope + \'"]\')).focus({preventScroll: true});\n    };\n    document.que'
    'rySelectorAll(".lane").forEach(button => button.addEventListener("click", () => { scope = button.dat'
    'aset.scope; shown = 25; render(); }));\n    document.querySelectorAll(".sort").forEach(button => butt'
    'on.addEventListener("click", () => {\n      const key = button.dataset.sort;\n      sortDirection = ke'
    'y === sortKey ? -sortDirection : key === "title" || key === "state" ? 1 : -1;\n      sortKey = key;\n '
    '     render();\n    }));\n    ["event-type", "state", "region"].forEach(id => byId(id).addEventListene'
    'r("change", () => { shown = 25; render(); }));\n    byId("search").addEventListener("input", () => { '
    'shown = 25; render(); });\n    byId("reset").addEventListener("click", () => {\n      byId("search").v'
    'alue = "";\n      ["event-type", "state", "region"].forEach(id => byId(id).value = "all");\n      scop'
    'e = "all"; shown = 25; render();\n    });\n    byId("show-more").addEventListener("click", () => { sho'
    'wn += 25; render(); });\n    byId("print-report").addEventListener("click", () => window.print());\n  '
    '  window.addEventListener("beforeprint", () => { printing = true; render(); });\n    window.addEventL'
    'istener("afterprint", () => { printing = false; render(); });\n    render();\n  } catch (error) {\n    '
    'document.getElementById("verdict").textContent = "Report did not initialize";\n    errorBox.hidden = '
    'false;\n    errorBox.textContent = "The offline report could not initialize. Do not interpret this as'
    ' an empty source. Open the separately delivered complete JSON/CSV files and report the render error '
    'to the operator.";\n    console.error("Offline report initialization failed", error);\n  }\n})();\n</scr'
    'ipt>\n</body>\n</html>\n'
)
# END BUILD-TIME ASSETS


SIDECAR_TOKEN_ISSUER = "adc-msi-sidecar"


def normalize_sidecar_claims(claims):
    """Map Azure SRE Agent sandbox token claims onto the standard Entra names.

    Python tools in the SRE Agent sandbox receive placeholder tokens issued by the identity sidecar
    (iss "adc-msi-sidecar") that the platform proxy replaces with the real managed identity token at egress.
    They carry tid, clientId and scp instead of aud/appid, so tenant, client and audience stay verifiable.
    """
    if not isinstance(claims, dict) or claims.get("iss") != SIDECAR_TOKEN_ISSUER:
        return claims
    scope = claims.get("scp") if isinstance(claims.get("scp"), str) else ""
    audience = scope[:-len("/.default")] if scope.endswith("/.default") else scope
    if audience.rstrip("/").lower() == "https://management.core.windows.net":
        audience = "https://management.azure.com"
    return dict(claims, appid=claims.get("clientId") or claims.get("cid") or None, aud=audience or None)


class EvidenceError(RuntimeError):
    def __init__(self, code, message, source="validation", http_status=None, receipt=None):
        super().__init__(message)
        self.code = code
        self.source = source
        self.http_status = http_status
        self.receipt = receipt

    def document(self):
        result = {"code": self.code, "source": self.source, "message": str(self)}
        if self.http_status is not None:
            result["http_status"] = self.http_status
        return result


def utc_now():
    return datetime.now(timezone.utc)


def iso(value):
    value = value.astimezone(timezone.utc)
    return value.isoformat(timespec="microseconds" if value.microsecond else "seconds").replace("+00:00", "Z")


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def decode_json(data):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON object key.")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("Nonfinite JSON constant.")

    result = json.loads(data, object_pairs_hook=unique_object, parse_constant=reject_constant)
    pending = [(result, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValueError("JSON nesting exceeds its explicit bound.")
        if isinstance(item, dict):
            for key in item:
                key.encode("utf-8")
            pending.extend((value, depth + 1) for value in item.values())
        elif isinstance(item, list):
            pending.extend((value, depth + 1) for value in item)
        elif isinstance(item, str):
            item.encode("utf-8")
        elif isinstance(item, float) and not (-float("inf") < item < float("inf")):
            raise ValueError("Nonfinite JSON number.")
    return result


def response_bytes(value):
    return len(json.dumps(value).encode("utf-8"))


def budget_response(value):
    if response_bytes(value) > TRANSPORT_BYTES:
        raise EvidenceError("response_size_exceeded", "Default-serialized tool result exceeds 3500 bytes; no truncated result is returned.", "transport")
    return value


def configured_guid(value, name):
    try:
        valid = isinstance(value, str) and str(UUID(value)) == value.lower() and UUID(value).int != 0
    except (ValueError, AttributeError):
        valid = False
    if not valid:
        raise EvidenceError("configuration_required", "Set a real fixed " + name + " in the administrator-owned code before authentication.", "configuration")
    return value.lower()


def plain_text(value, field, maximum, empty=False):
    if not isinstance(value, str) or len(value) > maximum or (not empty and not value.strip()) or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value):
        raise EvidenceError("invalid_parameter", field + " must be bounded plain text.", "parameters")
    return value.strip()


def configuration():
    config = {
        "subscription_id": configured_guid(SUBSCRIPTION_ID, "SUBSCRIPTION_ID"),
        "tenant_id": configured_guid(TENANT_ID, "TENANT_ID"),
        "client_id": configured_guid(MANAGED_IDENTITY_CLIENT_ID, "MANAGED_IDENTITY_CLIENT_ID"),
    }
    try:
        config["client_name"] = plain_text(CLIENT_NAME, "CLIENT_NAME", 120)
    except EvidenceError as exc:
        raise EvidenceError("invalid_branding", "CLIENT_NAME must contain 1 to 120 plain characters.", "branding") from exc
    return config


def logo_markup():
    try:
        alt = plain_text(COMPANY_LOGO_ALT_TEXT, "COMPANY_LOGO_ALT_TEXT", 120)
    except EvidenceError as exc:
        raise EvidenceError("invalid_company_logo", "Provide descriptive customer-logo alt text of 1 to 120 plain characters.", "branding") from exc
    if COMPANY_LOGO_DATA_URI == "":
        return '<span class="logo-placeholder">Customer logo</span>'
    if not isinstance(COMPANY_LOGO_DATA_URI, str):
        raise EvidenceError("invalid_company_logo", "The optional logo must be a PNG/JPEG base64 data URI.", "branding")
    if len(COMPANY_LOGO_DATA_URI) > ((MAX_LOGO_BYTES + 2) // 3) * 4 + 32:
        raise EvidenceError("invalid_company_logo", "Logo exceeds the 100000-byte raster bound.", "branding")
    match = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/]+={0,2})", COMPANY_LOGO_DATA_URI)
    if match is None:
        raise EvidenceError("invalid_company_logo", "Only an embedded PNG/JPEG is allowed; no remote URL or SVG.", "branding")
    try:
        data = base64.b64decode(match[2], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise EvidenceError("invalid_company_logo", "Logo base64 is invalid.", "branding") from exc
    if not 1 <= len(data) <= MAX_LOGO_BYTES:
        raise EvidenceError("invalid_company_logo", "Logo must contain 1 to 100000 raster bytes.", "branding")
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise EvidenceError("dependency_missing", "Configured branding requires Pillow raster validation.", "branding") from exc
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            width, height = image.size
            if (
                image.format != ("PNG" if match[1] == "png" else "JPEG")
                or not 1 <= width <= MAX_LOGO_DIMENSION
                or not 1 <= height <= MAX_LOGO_DIMENSION
                or getattr(image, "n_frames", 1) != 1
            ):
                raise EvidenceError("invalid_company_logo", "Use one frame, matching PNG/JPEG MIME, at most 2048 by 2048 pixels.", "branding")
            image.verify()
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise EvidenceError("invalid_company_logo", "The logo is not a complete valid raster.", "branding") from exc
    return (
        '<img src="' + html.escape(COMPANY_LOGO_DATA_URI, quote=True) + '" alt="'
        + html.escape(alt, quote=True) + '" width="' + str(width) + '" height="' + str(height) + '">'
    )


def parse_utc(value, field):
    if not isinstance(value, str) or len(value) > 40:
        raise EvidenceError("invalid_time", field + " must be an ISO 8601 UTC timestamp.", "parameters")
    fraction = re.search(r"\.(\d+)", value)
    if fraction is not None and any(char != "0" for char in fraction[1][6:]):
        raise EvidenceError("invalid_time", field + " supports at most microsecond precision; no sub-microsecond input is rounded silently.", "parameters")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidenceError("invalid_time", field + " must be an ISO 8601 UTC timestamp.", "parameters") from exc
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise EvidenceError("invalid_time", field + " requires Z or an explicit zero UTC offset.", "parameters")
    return result.astimezone(timezone.utc)


def parameters(operation, period, start_utc, end_utc, view, event_type, state, time_scope, search, limit, offset, reference):
    enums = {
        "operation": (operation, ("report", "query")),
        "period": (period, ("auto", "previous_month", "last_24h", "last_7d", "custom")),
        "view": (view, ("summary", "events", "resources", "coverage")),
        "event_type": (event_type, ("all", *EVENT_TYPES)),
        "state": (state, ("all", "Active", "Resolved", "Unknown")),
        "time_scope": (time_scope, TEMPORAL_SCOPES),
    }
    for field, (value, allowed) in enums.items():
        if not isinstance(value, str) or value not in allowed:
            raise EvidenceError("invalid_parameter", field + " must be one of its documented values.", "parameters")
    if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or not 0 <= offset <= 10_000:
        raise EvidenceError("invalid_parameter", "limit requires int 1-50 and offset int 0-10000; booleans/floats are rejected.", "parameters")
    search = plain_text(search, "search", 160, empty=True)
    if operation == "report" and (view != "summary" or event_type != "all" or state != "all" or time_scope != "all" or search or limit != 10 or offset != 0):
        raise EvidenceError("invalid_combination", "Report mode retains all collected evidence; use default query-only filters and paging.", "parameters")
    if view in ("summary", "coverage") and (event_type != "all" or state != "all" or time_scope != "all" or search):
        raise EvidenceError("invalid_combination", "Event filters apply only to events/resources, not summary/coverage.", "parameters")
    selected = ("previous_month" if operation == "report" else "last_24h") if period == "auto" else period
    if selected == "custom":
        start, end = parse_utc(start_utc, "start_utc"), parse_utc(end_utc, "end_utc")
    else:
        if start_utc != "" or end_utc != "":
            raise EvidenceError("invalid_combination", "start_utc/end_utc are accepted only with period=custom.", "parameters")
        if selected == "previous_month":
            end = reference.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            start = (end - timedelta(days=1)).replace(day=1)
        else:
            end = reference
            start = end - timedelta(days=1 if selected == "last_24h" else 7)
    if not start < end <= reference or end - start > timedelta(days=MAX_REQUESTED_DAYS) or start < reference - timedelta(days=RETAINED_LOOKBACK_DAYS):
        raise EvidenceError("invalid_window", "Request a past UTC window of at most 93 days within the 365-day retained-source lookback.", "parameters")
    return {
        "operation": operation, "view": view, "event_type": event_type, "state": state,
        "time_scope": time_scope, "search": search, "limit": limit, "offset": offset,
        "window": {"period": selected, "start_utc": iso(start), "end_utc_exclusive": iso(end), "basis": "lastUpdateTime"},
        "source_query_start_utc": iso(reference - timedelta(days=RETAINED_LOOKBACK_DAYS)),
    }


def events_url(config, query_start, upstream_filter=True):
    query = {"api-version": API_VERSION, "queryStartTime": query_start}
    if upstream_filter:
        query["$filter"] = UPSTREAM_FILTER
    return ORIGIN + "/subscriptions/" + config["subscription_id"] + "/providers/Microsoft.ResourceHealth/events?" + urlencode(query)


def resources_url(config, tracking_id):
    if not isinstance(tracking_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", tracking_id) is None:
        raise EvidenceError("invalid_event_identity", "Event name cannot be used as a bounded native event path.", "source_scope")
    return (
        ORIGIN + "/subscriptions/" + config["subscription_id"]
        + "/providers/Microsoft.ResourceHealth/events/" + quote(tracking_id, safe="")
        + "/impactedResources?api-version=" + API_VERSION
    )


def query_pairs(url, source):
    try:
        pairs = parse_qsl(urlsplit(url).query, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise EvidenceError("unsafe_source_url", "Source URL has malformed query parameters.", source) from exc
    result = {}
    for key, value in pairs:
        key = key.casefold()
        if key in result:
            raise EvidenceError("unsafe_source_url", "Source URL repeats a query parameter.", source)
        result[key] = value
    return result


def validate_request(url, config):
    if not isinstance(url, str) or len(url) > 16_000 or re.search(r"[\x00-\x20\x7f\\]|%(?![0-9A-Fa-f]{2})", url):
        raise EvidenceError("unsafe_source_url", "Source URL is not a bounded HTTPS native request.", "source_scope")
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise EvidenceError("unsafe_source_url", "Source URL has an invalid authority.", "source_scope") from exc
    prefix = "/subscriptions/" + config["subscription_id"] + "/providers/Microsoft.ResourceHealth/events"
    if parsed.scheme != "https" or parsed.netloc.casefold() != "management.azure.com" or parsed.fragment:
        raise EvidenceError("unsafe_source_url", "Only the fixed ARM origin is allowed; no redirects or credentials in URLs.", "source_scope")
    decoded = unquote(parsed.path)
    if decoded != parsed.path or "\\" in decoded or any(part in (".", "..") for part in decoded.split("/")):
        raise EvidenceError("unsafe_source_url", "Encoded paths, traversal and alternate separators are forbidden.", "source_scope")
    query = query_pairs(url, "source_scope")
    continuation = {"$skiptoken", "skiptoken"}
    if query.get("api-version") != API_VERSION or any(not query[key] for key in continuation & query.keys()):
        raise EvidenceError("unsafe_source_url", "Native API version and nonempty continuation are required.", "source_scope")
    if parsed.path == prefix:
        if set(query) - continuation - {"$filter"} != {"api-version", "querystarttime"}:
            raise EvidenceError("unsafe_source_url", "Only the native subscription feed with explicit queryStartTime is allowed; categories are selected locally.", "source_scope")
        if "$filter" in query and query["$filter"] != UPSTREAM_FILTER:
            raise EvidenceError("unsafe_source_url", "The only accepted filter is the fixed upstream HealthAdvisory exclusion.", "source_scope")
        parse_utc(query["querystarttime"], "queryStartTime")
    elif re.fullmatch(re.escape(prefix) + r"/[A-Za-z0-9][A-Za-z0-9_-]{0,127}/impactedResources", parsed.path):
        if set(query) - continuation != {"api-version"}:
            raise EvidenceError("unsafe_source_url", "Impacted-resource requests accept only the fixed API version and continuation.", "source_scope")
    else:
        raise EvidenceError("unsafe_source_url", "Only configured subscription events and their impactedResources may be read.", "source_scope")


def next_link(link, initial, config):
    if not isinstance(link, str) or len(link) > 16_000:
        raise EvidenceError("invalid_pagination", "Continuation must be a bounded native URL.", "pagination")
    try:
        authority = urlsplit(link)
        default_port = (authority.hostname or "") == "management.azure.com" and authority.port == 443
    except ValueError as exc:
        raise EvidenceError("invalid_pagination", "Continuation has an invalid authority.", "pagination") from exc
    if default_port:
        # Some providers write the default port :443 into nextLink; the request guard expects the bare origin.
        link = urlunsplit((authority.scheme, "management.azure.com", authority.path, authority.query, authority.fragment))
    query, required = query_pairs(link, "pagination"), query_pairs(initial, "pagination")
    if query.get("api-version") != required["api-version"]:
        raise EvidenceError("invalid_pagination", "Continuation changed/omitted the fixed API version.", "pagination")
    # The documented continuation form omits queryStartTime and $filter; restore the fixed values, recorded per page.
    omitted = [name for name in ("queryStartTime", "$filter") if name.casefold() in required and name.casefold() not in query]
    if omitted:
        try:
            parts = urlsplit(link)
        except ValueError as exc:
            raise EvidenceError("invalid_pagination", "Continuation has an invalid authority.", "pagination") from exc
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
        pairs += [(name, required[name.casefold()]) for name in omitted]
        link = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), parts.fragment))
        query.update({name.casefold(): required[name.casefold()] for name in omitted})
    validate_request(link, config)
    current, original = urlsplit(link), urlsplit(initial)
    if current.path != original.path:
        raise EvidenceError("invalid_pagination", "Continuation changed the source resource path.", "pagination")
    if any(query.get(key) != value for key, value in required.items()) or set(query) - set(required) - {"$skiptoken", "skiptoken"}:
        raise EvidenceError("invalid_pagination", "Continuation changed/omitted query scope or added an unsupported parameter.", "pagination")
    if "$skiptoken" in query and "skiptoken" in query:
        raise EvidenceError("invalid_pagination", "Continuation supplied ambiguous skip tokens.", "pagination")
    return link


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class NativeReader:
    def __init__(self, config):
        try:
            from azure.identity import ManagedIdentityCredential, CredentialUnavailableError
            from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
        except ImportError as exc:
            raise EvidenceError("dependency_missing", "Install azure-identity; no human/CLI credential fallback is available.", "identity") from exc
        self.config = config
        self.credential = ManagedIdentityCredential(
            client_id=config["client_id"], connection_timeout=5, read_timeout=10, retry_total=0,
        )
        self.auth_errors = (CredentialUnavailableError, ClientAuthenticationError, ServiceRequestError)
        self.opener = build_opener(NoRedirect())
        self.deadline = time.monotonic() + MAX_COLLECTION_SECONDS
        self.attempt_count = 0
        self.cached_token = None

    def close(self):
        self.credential.close()

    def token(self):
        if self.cached_token is not None and self.cached_token.expires_on > time.time() + 60:
            return self.cached_token.token
        try:
            token = self.credential.get_token(ORIGIN + "/.default")
        except self.auth_errors as exc:
            raise EvidenceError("authentication_failed", "The fixed managed identity could not acquire an ARM token.", "identity") from exc
        try:
            body = token.token.split(".")[1]
            claims = decode_json(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            claims = normalize_sidecar_claims(claims)
        except (AttributeError, IndexError, ValueError, RecursionError, binascii.Error) as exc:
            raise EvidenceError("identity_mismatch", "Managed-identity token claims could not be verified; token data is excluded.", "identity") from exc
        if not isinstance(claims, dict) or (
            str(claims.get("tid", "")).lower() != self.config["tenant_id"]
            or str(claims.get("appid", claims.get("azp", ""))).lower() != self.config["client_id"]
            or str(claims.get("aud", "")).rstrip("/") != ORIGIN
        ):
            raise EvidenceError("identity_mismatch", "Token tenant/client/audience differs from fixed configuration.", "identity")
        self.cached_token = token
        return token.token

    def get(self, url, source):
        validate_request(url, self.config)
        attempts = []
        for attempt in range(2):
            if self.attempt_count >= MAX_HTTP_ATTEMPTS or time.monotonic() >= self.deadline:
                raise EvidenceError("collection_bound", "The shared request/deadline bound was reached; remaining evidence is unavailable.", source, receipt={"attempts": attempts})
            self.attempt_count += 1
            token = self.token()
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise EvidenceError("collection_bound", "The collection deadline expired during managed-identity acquisition; no ARM request was sent.", source, receipt={"attempts": attempts})
            request = Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"}, method="GET")
            started = iso(utc_now())
            try:
                try:
                    response = self.opener.open(request, timeout=max(0.1, min(20, remaining)))
                except HTTPError as exc:
                    response = exc
                with response:
                    status = response.code
                    request_id = response.headers.get("x-ms-request-id", "")
                    retry_after = response.headers.get("Retry-After", "")
                    chunks, length, complete = [], 0, False
                    while length <= MAX_RESPONSE_BYTES:
                        if time.monotonic() >= self.deadline:
                            attempts.append({
                                "started_at_utc": started, "finished_at_utc": iso(utc_now()),
                                "http_status": status, "body_incomplete": True, "response_bytes_observed": length,
                            })
                            raise EvidenceError("collection_bound", "The collection deadline expired while reading the native response; an incomplete body was not accepted.", source, status, {"attempts": attempts})
                        # read1 permits a deadline check between buffered network reads.
                        chunk = response.read1(min(65_536, MAX_RESPONSE_BYTES + 1 - length))
                        if not chunk:
                            complete = True
                            break
                        chunks.append(chunk)
                        length += len(chunk)
                    data = b"".join(chunks)
            except (URLError, TimeoutError, OSError, HTTPException) as exc:
                attempts.append({"started_at_utc": started, "finished_at_utc": iso(utc_now()), "http_status": None, "code": "transport_failed"})
                raise EvidenceError("transport_failed", "Native HTTPS read failed; no empty response was substituted.", source, receipt={"attempts": attempts}) from exc
            receipt = {
                "started_at_utc": started, "finished_at_utc": iso(utc_now()),
                "http_status": status, "response_bytes": len(data),
                "response_complete": complete,
                "request_id": request_id, "response_sha256": hashlib.sha256(data).hexdigest(),
            }
            attempts.append(receipt)
            if len(data) > MAX_RESPONSE_BYTES:
                raise EvidenceError("source_response_too_large", "Native response exceeds 20000000 bytes; an incomplete body was not accepted.", source, status, {"attempts": attempts})
            try:
                payload = decode_json(data)
            except (ValueError, UnicodeDecodeError, RecursionError) as exc:
                raise EvidenceError("invalid_response_json", "Native response is not valid bounded JSON; raw non-JSON bodies are excluded.", source, status, {"attempts": attempts}) from exc
            if status in (429, 500, 502, 503, 504) and attempt == 0:
                receipt["error_response"] = payload
                delay = min(int(retry_after), 2) if re.fullmatch(r"[0-9]{1,4}", retry_after) else 1
                time.sleep(min(delay, max(0, self.deadline - time.monotonic())))
                continue
            return {"http_status": status, "payload": payload, "attempts": attempts, "observed_at_utc": receipt["finished_at_utc"]}
        raise EvidenceError("source_retry_exhausted", "Native retry bound was exhausted.", source)


def source_error(code, message, source, http_status=None):
    return EvidenceError(code, message, source, http_status).document()


def record_in_scope(raw, kind, config, tracking_id=None):
    if not isinstance(raw, dict):
        return "Record is not an object."
    identity = raw.get("id")
    prefix = "/subscriptions/" + config["subscription_id"] + "/providers/Microsoft.ResourceHealth/events/"
    if not isinstance(identity, str) or "\\" in identity or "%" in identity or "?" in identity or "#" in identity or any(part in (".", "..") for part in identity.split("/")):
        return "Record has no safe native subscription identity."
    if kind == "events":
        name = raw.get("name")
        if not isinstance(name, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", name) is None:
            return "Event identity is outside the fixed subscription or cannot be verified."
        accepted_ids = (
            prefix + name, "/providers/Microsoft.ResourceHealth/events/" + name,
            "Microsoft.ResourceHealth/events/" + name,
        )
        if identity.casefold() not in [candidate.casefold() for candidate in accepted_ids]:
            return "Event identity is outside the fixed subscription or cannot be verified."
        props = raw.get("properties")
        if not isinstance(props, dict) or props.get("eventType") not in EVENT_TYPES or (props.get("isEventSensitive") is not None and props.get("isEventSensitive") is not False):
            return "Event category/sensitivity is outside the fixed nonsensitive category read."
    else:
        prefixes = (
            prefix + tracking_id + "/impactedResources/",
            "/providers/Microsoft.ResourceHealth/events/" + tracking_id + "/impactedResources/",
            "Microsoft.ResourceHealth/events/" + tracking_id + "/impactedResources/",
        )
        expected = next((item for item in prefixes if identity.casefold().startswith(item.casefold())), None)
        if expected is None or not identity[len(expected):] or "/" in identity[len(expected):]:
            return "Impacted-resource record identity is outside its subscription event."
        props = raw.get("properties")
        target = props.get("targetResourceId") if isinstance(props, dict) else None
        if isinstance(target, str) and target.casefold().startswith("/subscriptions/") and not target.casefold().startswith(("/subscriptions/" + config["subscription_id"] + "/").casefold()):
            return "Published target resource belongs to a different subscription."
    return None


def pointer_token(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def is_same_as(value):
    return isinstance(value, dict) and len(value) == 1 and isinstance(value.get(SAME_AS), str)


def contains_marker_key(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if SAME_AS in item or NOT_IN_HTML in item:
                return True
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def compact_record(record, guard=True):
    """Write each repeated value of one source record once; later copies point to the first.

    Service Health repeats one update history for every impacted region and the description as its latest update.
    A string, array or object of at least REPEATED_VALUE_MIN_BYTES serialized bytes that equals an earlier value
    of the same record becomes {"$same_as": "<RFC 6901 JSON Pointer from the record root>"}. restore_record
    reverses this exactly. Returns (record, markers); markers is None when the source record already uses a
    marker key, so it is kept verbatim rather than made ambiguous.
    """
    if guard and contains_marker_key(record):
        return record, None
    shapes, keys, first, markers = {}, {}, {}, 0

    def shape(value):
        # SHA-256 over the exact json_text structure and its UTF-8 size, built bottom-up once per object.
        known = shapes.get(id(value))
        if known is not None:
            return known
        if isinstance(value, dict):
            parts, size = [b"d"], 2 + max(0, len(value) - 1)
            for key, item in value.items():
                if key not in keys:
                    key_text = json_text(key).encode("utf-8")
                    keys[key] = (hashlib.sha256(key_text).digest(), len(key_text))
                key_digest, key_size = keys[key]
                digest, item_size = shape(item)
                parts += [key_digest, digest]
                size += key_size + 1 + item_size
        elif isinstance(value, list):
            parts, size = [b"l"], 2 + max(0, len(value) - 1)
            for item in value:
                digest, item_size = shape(item)
                parts.append(digest)
                size += item_size
        else:
            text = json_text(value).encode("utf-8")
            parts, size = [b"s" if isinstance(value, str) else b"v", text], len(text)
        shapes[id(value)] = result = (hashlib.sha256(b"".join(parts)).digest(), size)
        return result

    def visit(value, pointer):
        nonlocal markers
        if isinstance(value, (str, list, dict)):
            digest, size = shape(value)
            if size >= REPEATED_VALUE_MIN_BYTES:
                if digest in first:
                    markers += 1
                    return {SAME_AS: first[digest]}
                first[digest] = pointer
        if isinstance(value, dict):
            return {key: visit(item, pointer + "/" + pointer_token(key)) for key, item in value.items()}
        if isinstance(value, list):
            return [visit(item, pointer + "/" + str(index)) for index, item in enumerate(value)]
        return value

    return visit(record, ""), markers


def restore_record(record):
    """Inverse of compact_record. Every marker of one pointer resolves to one shared object: copy before mutating."""
    resolved = {}

    def invalid():
        return EvidenceError("invalid_repeated_value_reference", "A repeated-value reference does not name an earlier value of its record.", "artifact_encoding")

    def resolve(pointer, chain):
        if pointer in resolved:
            return resolved[pointer]
        if chain > 200 or not pointer.startswith("/"):
            raise invalid()
        node = record
        try:
            for token in pointer.split("/")[1:]:
                if is_same_as(node):
                    node = resolve(node[SAME_AS], chain + 1)
                token = token.replace("~1", "/").replace("~0", "~")
                node = node[int(token)] if isinstance(node, list) else node[token]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise invalid() from exc
        resolved[pointer] = value = visit(node, chain + 1)
        return value

    def visit(value, chain):
        if is_same_as(value):
            return resolve(value[SAME_AS], chain + 1)
        if isinstance(value, dict):
            return {key: visit(item, chain) for key, item in value.items()}
        if isinstance(value, list):
            return [visit(item, chain) for item in value]
        return value

    try:
        return visit(record, 0)
    except RecursionError as exc:
        raise invalid() from exc


def charge_evidence(page, evidence_budget, source_id):
    evidence_budget["bytes"] += len(json_text(page).encode("utf-8"))
    if evidence_budget["bytes"] > ARTIFACT_BYTES:
        raise EvidenceError("collected_evidence_too_large", "Accepted source evidence alone exceeds the complete JSON artifact bound; no fields were dropped and no report files were written.", source_id)


def read_pages(reader, initial, source_id, kind, config, tracking_id=None, evidence_budget=None):
    evidence_budget = evidence_budget if evidence_budget is not None else {"bytes": 0}
    receipt = {
        "source_id": source_id, "kind": kind,
        "included_event_types": list(EVENT_TYPES) if kind == "events" else None,
        "tracking_id": tracking_id, "subscription_id": config["subscription_id"],
        "api_version": API_VERSION, "status": "not_collected",
        "initial_request_url": initial, "records_received": 0, "records_accepted": 0,
        "records_excluded_by_scope": 0, "excluded_event_types": {},
        "pages": [], "errors": [], "redactions": [],
        "pagination_complete": False, "duplicate_native_ids": 0, "same_as_markers": 0,
    }
    rows, visited, identities = [], set(), set()
    current = initial
    limit = MAX_EVENT_RECORDS if kind == "events" else MAX_SOURCE_RECORDS
    while len(receipt["pages"]) < MAX_PAGES:
        if current in visited:
            receipt["errors"].append(source_error("pagination_loop", "A continuation repeated an already-read page.", source_id))
            break
        visited.add(current)
        page = {"page": len(receipt["pages"]) + 1, "request_method": "GET", "request_url": current}
        receipt["pages"].append(page)
        try:
            result = reader.get(current, source_id)
        except EvidenceError as exc:
            page.update(exc.receipt or {})
            page["http_status"] = exc.http_status
            receipt["errors"].append(exc.document())
            charge_evidence(page, evidence_budget, source_id)
            break
        page.update({
            "http_status": result["http_status"], "observed_at_utc": result["observed_at_utc"],
            "attempts": result["attempts"],
        })
        if result["http_status"] != 200:
            page["response"] = copy.deepcopy(result["payload"])
            receipt["errors"].append(source_error("native_http_error", "Native source returned HTTP " + str(result["http_status"]) + "; this is not an empty inventory.", source_id, result["http_status"]))
            charge_evidence(page, evidence_budget, source_id)
            break
        payload = result["payload"]
        if not isinstance(payload, dict) or not isinstance(payload.get("value"), list):
            page["response"] = copy.deepcopy(payload)
            receipt["errors"].append(source_error("invalid_list_shape", "Native list response is missing its value array.", source_id, 200))
            charge_evidence(page, evidence_budget, source_id)
            break
        page["response"] = {key: copy.deepcopy(value) for key, value in payload.items() if key != "value"}
        accepted = []
        verbatim = []
        excluded = 0
        for index, raw in enumerate(payload["value"]):
            receipt["records_received"] += 1
            props = raw.get("properties") if isinstance(raw, dict) else None
            category = props.get("eventType") if isinstance(props, dict) else None
            if kind == "events" and isinstance(category, str) and category and category not in EVENT_TYPES:
                receipt["records_excluded_by_scope"] += 1
                receipt["excluded_event_types"][category] = receipt["excluded_event_types"].get(category, 0) + 1
                excluded += 1
                continue
            reason = record_in_scope(raw, kind, config, tracking_id)
            if reason:
                receipt["redactions"].append({"page": page["page"], "record_index": index, "reason": reason})
                continue
            accepted_index = len(accepted)
            stored, markers = compact_record(raw)
            if markers is None:
                verbatim.append(accepted_index)
                stored = copy.deepcopy(raw)
            else:
                receipt["same_as_markers"] += markers
            accepted.append(stored)
            native_id = raw["id"].casefold()
            if native_id in identities:
                receipt["duplicate_native_ids"] += 1
            identities.add(native_id)
            rows.append((copy.deepcopy(raw), {
                "source_id": source_id, "page": page["page"], "record_index": accepted_index,
                "original_record_index": index, "observed_at_utc": result["observed_at_utc"],
            }))
        page["response"]["value"] = accepted
        page["records_received"] = len(payload["value"])
        page["records_accepted"] = len(accepted)
        page["records_excluded_by_scope"] = excluded
        if verbatim:
            page["verbatim_record_indices"] = verbatim
        receipt["records_accepted"] = len(rows)
        charge_evidence(page, evidence_budget, source_id)
        if len(rows) > limit:
            receipt["errors"].append(source_error("source_record_bound", "The source record bound was exceeded; accepted returned records remain in the export but coverage is partial.", source_id))
            break
        if payload.get("error") is not None:
            receipt["errors"].append(source_error("partial_response", "Native response contains an error alongside its list; returned records are retained.", source_id))
            break
        continuation = payload.get("nextLink")
        if continuation in (None, ""):
            receipt["pagination_complete"] = True
            break
        page["continuation_received"] = True
        try:
            current = next_link(continuation, initial, config)
            page["continuation_query_start_restored"] = current != continuation
            supplied, effective = query_pairs(continuation, "pagination"), query_pairs(current, "pagination")
            restored = [name for name in ("queryStartTime", "$filter") if name.casefold() in effective and name.casefold() not in supplied]
            if restored:
                page["continuation_restored_parameters"] = restored
        except EvidenceError as exc:
            receipt["errors"].append(exc.document())
            break
    else:
        receipt["errors"].append(source_error("source_page_bound", "The per-list 25-page bound was reached with an outstanding continuation.", source_id))
    if receipt["redactions"]:
        receipt["errors"].append(source_error("source_scope_violation", "Unexpected records were redacted from this nonsensitive subscription-only export; inspect the redaction ledger.", source_id))
    if receipt["duplicate_native_ids"]:
        receipt["errors"].append(source_error("duplicate_native_ids", "Repeated native IDs were retained as separate observations; unique-event completeness is uncertain.", source_id))
    if receipt["errors"]:
        first_status = receipt["errors"][0].get("http_status")
        not_collected = receipt["errors"][0]["code"] == "not_collected_in_replay"
        receipt["status"] = "partial" if rows else "not_collected" if not_collected else "denied" if first_status in (401, 403) else "unavailable"
    else:
        receipt["status"] = "complete" if rows else "successful_empty_in_scope" if receipt["records_excluded_by_scope"] else "successful_empty"
    return rows, receipt


def source_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return result.astimezone(timezone.utc) if result.tzinfo is not None else None


def clock_key(value):
    parsed = source_time(value)
    if parsed is None:
        return None
    match = re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.(\d{1,9}))?(?:Z|[+-]\d{2}:\d{2})", value)
    if match is None:
        return None
    elapsed = parsed - datetime(1970, 1, 1, tzinfo=timezone.utc)
    fraction = int(((match[1] or "") + "000000000")[:9])
    return (elapsed.days * 86_400 + elapsed.seconds) * 1_000_000_000 + fraction


def source_utc_display(value):
    if clock_key(value) is None:
        return None
    parsed = source_time(value).replace(microsecond=0)
    fraction = re.search(r"\.(\d+)", value)
    return iso(parsed).removesuffix("Z") + ("." + fraction[1] if fraction else "") + "Z"


def scalar(value):
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    return None


def normalize_event(raw, ref, params, reference, key):
    props = raw["properties"]
    uncertain = []
    times = {}
    for field in ("impactStartTime", "impactMitigationTime", "lastUpdateTime"):
        original = props.get(field)
        times[field] = clock_key(original)
        if times[field] is None:
            uncertain.append(field + " missing/invalid; original value retained.")
    status = props.get("status") if props.get("status") in ("Active", "Resolved") else "Unknown"
    if status == "Unknown":
        uncertain.append("Native current status missing/unrecognized.")
    start, end = clock_key(params["window"]["start_utc"]), clock_key(params["window"]["end_utc_exclusive"])
    reference_key = clock_key(iso(reference))
    updated = times["lastUpdateTime"]
    impact_start = times["impactStartTime"]
    mitigation = times["impactMitigationTime"]
    if impact_start is None:
        timing = "unknown"
    elif mitigation is not None and mitigation < impact_start:
        timing = "inconsistent_source_dates"
        uncertain.append("Source mitigation precedes impact start; no ongoing/future interval is established.")
    elif impact_start > reference_key:
        timing = "future_published_start"
    elif mitigation is not None and mitigation <= reference_key:
        timing = "source_mitigation_at_or_before_reference"
    elif mitigation is not None:
        timing = "between_source_start_and_mitigation"
    else:
        timing = "published_start_without_mitigation"
    if status == "Active" and timing == "source_mitigation_at_or_before_reference":
        uncertain.append("Native status is Active but source mitigation is at/before the reference; ongoing impact is not established.")
    services, regions = [], []
    impact = props.get("impact")
    if isinstance(impact, list):
        for item in impact:
            if not isinstance(item, dict):
                continue
            service = scalar(item.get("impactedService"))
            if service and service not in services:
                services.append(service)
            region_items = item.get("impactedRegions")
            if isinstance(region_items, list):
                for region_item in region_items:
                    region = scalar(region_item.get("impactedRegion")) if isinstance(region_item, dict) else None
                    if region and region not in regions:
                        regions.append(region)
    if not services:
        uncertain.append("No structured impacted service supplied.")
    if not regions:
        uncertain.append("No structured impacted region supplied.")
    if updated is not None and updated > reference_key:
        uncertain.append("lastUpdateTime is later than the run reference; the read is not an atomic as-of snapshot.")
    return {
        "event_key": key, "id": raw["id"], "tracking_id": raw["name"],
        "event_type": props["eventType"], "native_status": status,
        "title": scalar(props.get("title")) or "Untitled source event",
        "summary": scalar(props.get("summary")),
        "event_level": scalar(props.get("eventLevel")), "event_source": scalar(props.get("eventSource")),
        "impact_start_original": props.get("impactStartTime"), "mitigation_time_original": props.get("impactMitigationTime"),
        "last_update_original": props.get("lastUpdateTime"),
        "impact_start_utc": source_utc_display(props.get("impactStartTime")),
        "mitigation_time_utc": source_utc_display(props.get("impactMitigationTime")),
        "last_update_utc": source_utc_display(props.get("lastUpdateTime")),
        "services": services, "regions": regions, "source_ref": ref,
        "published_timing": timing,
        "temporal": {
            "requested_updates": updated is not None and start <= updated < end,
            "active_now": status == "Active",
            "future_maintenance": props["eventType"] == "PlannedMaintenance" and status != "Resolved" and timing == "future_published_start",
        },
        "newness": "not_established", "support_case_reference": "not_collected",
        "uncertainties": uncertain, "resource_source_id": None, "resource_source_status": "not_collected", "resource_records": None,
    }


def normalize_resource(raw, ref, event, key):
    props = raw.get("properties") if isinstance(raw.get("properties"), dict) else {}
    target = scalar(props.get("targetResourceId"))
    return {
        "resource_key": key, "event_key": event["event_key"], "event_id": event["id"],
        "tracking_id": event["tracking_id"], "id": raw["id"],
        "target_resource_id": target, "target_resource_type": scalar(props.get("targetResourceType")),
        "target_region": scalar(props.get("targetRegion")), "source_ref": ref,
        "association": "published_potential_impact", "workload_outage": "not_measured",
        "uncertainties": [] if target else ["Source supplied no targetResourceId; record retained, not a resolved resource identity."],
    }


def read_event_feed(reader, config, params, evidence_budget, upstream_filter=True):
    """Read the events feed with the fixed upstream HealthAdvisory exclusion; only if the source rejects that query
    (HTTP 400), read the unfiltered feed as before. The events receipt states which of the two was read."""
    start = params["source_query_start_utc"]
    rows, receipt = read_pages(reader, events_url(config, start, upstream_filter), "events:subscription", "events", config, evidence_budget=evidence_budget)
    first = receipt["pages"][0] if receipt["pages"] else {}
    rejected = bool(upstream_filter and not rows and first.get("http_status") == 400)
    if rejected:
        rows, receipt = read_pages(reader, events_url(config, start, False), "events:subscription", "events", config, evidence_budget=evidence_budget)
    applied = bool(upstream_filter and first.get("http_status") == 200)
    upstream_types = {kind.casefold() for kind in UPSTREAM_EXCLUDED_EVENT_TYPES}
    # A 200 that still carries an excluded type means the source did not apply the filter; claim no upstream exclusion.
    ignored = applied and any(category.casefold() in upstream_types for category in receipt["excluded_event_types"])
    status = ("not_honoured_by_source" if ignored else "applied") if applied else "rejected_by_source" if rejected else "not_confirmed" if upstream_filter else "not_requested"
    receipt["upstream_filter"] = {
        "parameter": "$filter", "expression": UPSTREAM_FILTER if upstream_filter else None, "status": status,
        "excluded_event_types": list(UPSTREAM_EXCLUDED_EVENT_TYPES) if status == "applied" else [],
        "meaning": {
            "applied": "The source left out HealthAdvisory before sending the pages, so those records were neither received nor counted; other categories are received, excluded locally and counted.",
            "not_honoured_by_source": "The source accepted the filter but still returned HealthAdvisory records, so no upstream exclusion is claimed: the received ones were excluded locally and counted, and whether others were left out is not known.",
            "rejected_by_source": "The source rejected the filter, so the unfiltered feed was read; every category was received, excluded locally and counted.",
            "not_confirmed": "The filtered read did not return a first page, so whether the source applied the filter is not known; see the page errors.",
            "not_requested": "The unfiltered feed was read; every category was received, excluded locally and counted.",
        }[status],
        **({"rejected_attempt": first} if rejected else {}),
    }
    return rows, receipt


def collect(reader, config, params, reference, provenance="LIVE", upstream_filter=True):
    sources, events, resources = [], [], []
    evidence_budget = {"bytes": 0}
    rows, receipt = read_event_feed(reader, config, params, evidence_budget, upstream_filter)
    receipt["query_start_utc"] = params["source_query_start_utc"]
    receipt["time_basis"] = "lastUpdateTime lower bound; no source upper-bound/as-of guarantee"
    sources.append(receipt)
    upstream = receipt["upstream_filter"]
    restored_bytes = sum(len(json_text(raw).encode("utf-8")) for raw, _ in rows)
    for raw, ref in rows:
        events.append(normalize_event(raw, ref, params, reference, "event-" + str(len(events) + 1)))
    resource_receipts = {}
    for event in events:
        identity = event["tracking_id"].casefold()
        if identity not in resource_receipts:
            source_id = "resources:" + event["tracking_id"]
            rows, receipt = read_pages(reader, resources_url(config, event["tracking_id"]), source_id, "impactedResources", config, event["tracking_id"], evidence_budget)
            sources.append(receipt)
            resource_receipts[identity] = (rows, receipt)
            restored_bytes += sum(len(json_text(raw).encode("utf-8")) for raw, _ in rows)
        rows, receipt = resource_receipts[identity]
        event["resource_source_id"] = receipt["source_id"]
        event["resource_source_status"] = receipt["status"]
        event["resource_records"] = len(rows) if receipt["status"] in COMPLETE_SOURCE_STATUSES else None
        event["resource_records_observed"] = len(rows)
        if event["resource_records"] is None:
            event["uncertainties"].append("Impacted-resource source is incomplete; observed rows are a lower bound, not zero/full scope.")
        for raw, ref in rows:
            resources.append(normalize_resource(raw, ref, event, "resource-" + str(len(resources) + 1)))
    event_sources = [source for source in sources if source["kind"] == "events"]
    all_complete = all(source["status"] in COMPLETE_SOURCE_STATUSES for source in sources)
    observed_times = [page["observed_at_utc"] for source in sources for page in source["pages"] if "observed_at_utc" in page]
    updates = [(clock_key(event["last_update_original"]), event["last_update_original"]) for event in events if clock_key(event["last_update_original"]) is not None]
    written = [
        (index in page.get("verbatim_record_indices", ()), record)
        for source in sources for page in source["pages"] if "records_accepted" in page
        for index, record in enumerate(page["response"]["value"])
    ]
    return {
        "schema_version": SCHEMA_VERSION, "provenance": provenance,
        "client_name": config["client_name"], "subscription_id": config["subscription_id"],
        "reference_utc": iso(reference), "requested_window": params["window"],
        "collection_observed_utc": {"first": min(observed_times) if observed_times else None, "last": max(observed_times) if observed_times else None},
        "observed_last_update_extent": {
            "first_original": min(updates, key=lambda item: item[0])[1] if updates else None,
            "last_original": max(updates, key=lambda item: item[0])[1] if updates else None,
            "records_with_valid_time": len(updates), "missing_or_invalid": len(events) - len(updates),
            "meaning": "Extent of accepted observed records, not complete historical coverage.",
        },
        "source_query": {
            "query_start_utc": params["source_query_start_utc"], "basis": "lastUpdateTime",
            "lookback_days": (reference - source_time(params["source_query_start_utc"])).total_seconds() / 86_400,
            "upper_bound": "not_supported", "filter": UPSTREAM_FILTER if upstream["status"] == "applied" else None,
            "category_selection": {
                "applied": "The source excludes HealthAdvisory ($filter=" + UPSTREAM_FILTER + "); those records are not received or counted. ",
                "not_honoured_by_source": "The source accepted the HealthAdvisory filter but still returned HealthAdvisory records; no upstream exclusion is claimed. ",
                "rejected_by_source": "The source rejected the HealthAdvisory filter; the unfiltered feed was read. ",
                "not_confirmed": "The HealthAdvisory filter was requested but no first page confirmed it. ",
                "not_requested": "",
            }[upstream["status"]] + "ServiceIssue / PlannedMaintenance are selected locally; other received categories are counted and excluded without their bodies.",
            "retention": "Portal history 90 days; backend up to one year, not a completeness guarantee.",
            "active_scope": "Source-observed current Active records within returned retained data, regardless of impact-start month.",
        },
        "coverage": {
            "status": "complete_returned_pages" if all_complete else "partial",
            "historical_completeness": "not_proven", "current_state_as_of_history": "not_reconstructed",
            "newness": "not_established_without_baseline_or_reliable_publication_time",
            "event_source_successful_empty": all(source["status"] in ("successful_empty", "successful_empty_in_scope") for source in event_sources),
            "empty_meaning": "Successful-empty source validation only; no resilience or workload-health claim.",
            "support_cases": "not_collected", "workload_outages": "not_measured",
            "redacted_records": sum(len(source["redactions"]) for source in sources),
            "excluded_category_records": sum(source["records_excluded_by_scope"] for source in event_sources),
            "upstream_excluded_event_types": upstream["excluded_event_types"],
            "upstream_excluded_records": "not_received_not_counted" if upstream["excluded_event_types"] else None,
        },
        "record_encoding": {
            "repeated_values": (
                "Inside each accepted source record, a string, array or object of at least "
                + str(REPEATED_VALUE_MIN_BYTES) + " serialized UTF-8 bytes that repeats an earlier value of the same record "
                "is written once. Each later copy is {\"" + SAME_AS + "\": \"<RFC 6901 JSON Pointer from that record's root>\"}. "
                "Replacing every marker with the value it names restores the native record exactly; nothing is truncated or dropped."
            ),
            "verbatim_records": "A record that already contains a " + SAME_AS + " or " + NOT_IN_HTML + " key is written unchanged and listed in its page's verbatim_record_indices.",
            "normalized_events": "events[] do not repeat the full description; it stays in each source record at properties.description.",
            "min_value_bytes": REPEATED_VALUE_MIN_BYTES,
            "accepted_records": len(written),
            "records_with_same_as": sum(not verbatim and contains_marker_key(record) for verbatim, record in written),
            "same_as_markers": sum(source["same_as_markers"] for source in sources),
            "records_kept_verbatim": sum(verbatim for verbatim, _ in written),
            "accepted_record_bytes_restored": restored_bytes,
            "accepted_record_bytes_written": sum(len(json_text(record).encode("utf-8")) for _, record in written),
        },
        "events": events, "impacted_resources": resources, "sources": sources,
    }


def summary(snapshot):
    events = snapshot["events"]
    return {
        "event_records": len(events), "distinct_event_ids": len({event["id"].casefold() for event in events}),
        "native_event_records_received": sum(source["records_received"] for source in snapshot["sources"] if source["kind"] == "events"),
        "excluded_category_records": snapshot["coverage"]["excluded_category_records"],
        "upstream_excluded_event_types": snapshot["coverage"].get("upstream_excluded_event_types", []),
        "service_issue_records": sum(event["event_type"] == "ServiceIssue" for event in events),
        "planned_maintenance_records": sum(event["event_type"] == "PlannedMaintenance" for event in events),
        "requested_update_records": sum(event["temporal"]["requested_updates"] for event in events),
        "active_observed_records": sum(event["temporal"]["active_now"] for event in events),
        "future_maintenance_records": sum(event["temporal"]["future_maintenance"] for event in events),
        "impacted_resource_records": len(snapshot["impacted_resources"]),
        "incomplete_sources": sum(source["status"] not in COMPLETE_SOURCE_STATUSES for source in snapshot["sources"]),
    }


def matches(event, params):
    if params["event_type"] != "all" and event["event_type"] != params["event_type"]:
        return False
    if params["state"] != "all" and event["native_status"] != params["state"]:
        return False
    if params["time_scope"] != "all" and not event["temporal"][params["time_scope"]]:
        return False
    haystack = " ".join([event["id"], event["tracking_id"], event["title"], event["summary"] or "", *event["services"], *event["regions"]])
    return params["search"].casefold() in haystack.casefold()


def event_projection(event):
    return {key: event[key] for key in (
        "event_key", "tracking_id", "event_type", "native_status", "title", "last_update_original",
        "impact_start_original", "temporal", "resource_records", "resource_records_observed", "newness", "source_ref",
        "published_timing", "resource_source_id", "resource_source_status",
    )}


def query_snapshot(snapshot, params):
    selected = [event for event in snapshot["events"] if matches(event, params)]
    if params["view"] == "summary":
        rows = [summary(snapshot)]
    elif params["view"] == "events":
        rows = [event_projection(event) for event in selected]
    elif params["view"] == "resources":
        keys = {event["event_key"] for event in selected}
        rows = [row for row in snapshot["impacted_resources"] if row["event_key"] in keys]
    else:
        rows = [{
            "source_id": source["source_id"], "status": source["status"], "records_received": source["records_received"],
            "records_accepted": source["records_accepted"], "pages_attempted": len(source["pages"]),
            "pagination_complete": source["pagination_complete"], "errors": source["errors"],
            "redacted_records": len(source["redactions"]),
            "records_excluded_by_scope": source["records_excluded_by_scope"], "excluded_event_types": source["excluded_event_types"],
            **({"upstream_filter": source["upstream_filter"]["status"], "upstream_excluded_event_types": source["upstream_filter"]["excluded_event_types"]}
               if "upstream_filter" in source else {}),
        } for source in snapshot["sources"]]
    result = {
        "status": "partial" if snapshot["coverage"]["status"] == "partial" else "ok",
        "operation": "query", "view": params["view"], "provenance": snapshot["provenance"],
        "reference_utc": snapshot["reference_utc"], "requested_window": snapshot["requested_window"],
        "source_query_start_utc": snapshot["source_query"]["query_start_utc"],
        "collection_observed_utc": snapshot["collection_observed_utc"],
        "historical_completeness": "not_proven", "fresh_collection": True,
        "total_matched": len(rows), "requested_limit": params["limit"], "offset": params["offset"],
        "returned": 0, "has_more": False, "next_offset": None, "transport_capped": False, "rows": [],
    }
    desired = rows[params["offset"]:params["offset"] + params["limit"]]
    for row in desired:
        proposed = copy.deepcopy(result)
        proposed["rows"].append(row)
        proposed["returned"] += 1
        consumed = params["offset"] + proposed["returned"]
        proposed["has_more"] = consumed < len(rows)
        proposed["next_offset"] = consumed if proposed["has_more"] else None
        proposed["transport_capped"] = proposed["returned"] < len(desired)
        if response_bytes(proposed) > TRANSPORT_BYTES:
            if not result["rows"]:
                raise EvidenceError("query_row_too_large", "One complete projected row exceeds the chat budget. Request a report and inspect its complete JSON; no zero-row cursor is returned.", "transport")
            result["transport_capped"] = True
            break
        result = proposed
    return budget_response(result)


def source_page(snapshot, ref):
    source = next(item for item in snapshot["sources"] if item["source_id"] == ref["source_id"])
    return source["pages"][ref["page"] - 1]


def source_record(snapshot, ref):
    return source_page(snapshot, ref)["response"]["value"][ref["record_index"]]


def record_is_verbatim(snapshot, ref):
    return ref["record_index"] in source_page(snapshot, ref).get("verbatim_record_indices", ())


def restored_source_record(snapshot, ref):
    """The accepted native record as received: repeated-value markers resolved, verbatim records copied."""
    record = source_record(snapshot, ref)
    return copy.deepcopy(record) if record_is_verbatim(snapshot, ref) else restore_record(record)


def complete_event(snapshot, event):
    return {**event, "source_record": source_record(snapshot, event["source_ref"])}


def complete_resource(snapshot, resource):
    return {**resource, "source_record": source_record(snapshot, resource["source_ref"])}


EVENT_CSV_FIELDS = (
    "provenance", "subscription_id", "api_version", "reference_utc", "event_feed_query_start_utc", "requested_start_utc", "requested_end_utc_exclusive",
    "event_key", "id", "tracking_id", "event_type", "native_status", "published_timing", "title", "event_level",
    "services", "regions", "impact_start_original", "mitigation_time_original", "last_update_original",
    "requested_updates", "active_observed", "future_maintenance", "newness", "resource_records",
    "resource_records_observed", "resource_source_id", "resource_source_status", "source_id", "observed_at_utc", "details_json",
)
RESOURCE_CSV_FIELDS = (
    "provenance", "subscription_id", "api_version", "reference_utc", "event_feed_query_start_utc", "requested_start_utc", "requested_end_utc_exclusive",
    "resource_key", "id", "event_key", "tracking_id", "target_resource_id", "target_resource_type", "target_region",
    "association", "workload_outage", "source_id", "observed_at_utc", "details_json",
)


def csv_cell(value):
    if value is None:
        return ""
    text = json_text(value) if isinstance(value, (dict, list, bool)) else str(value)
    if text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def csv_document(rows, fields):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: csv_cell(row.get(field)) for field in fields})
    return stream.getvalue()


CSV_CONTEXT_FIELDS = (
    "provenance", "subscription_id", "api_version", "reference_utc", "event_feed_query_start_utc", "requested_start_utc", "requested_end_utc_exclusive",
)


def csv_context(snapshot):
    return {
        "provenance": snapshot["provenance"], "subscription_id": snapshot["subscription_id"], "api_version": API_VERSION,
        "reference_utc": snapshot["reference_utc"], "event_feed_query_start_utc": snapshot["source_query"]["query_start_utc"],
        "requested_start_utc": snapshot["requested_window"]["start_utc"],
        "requested_end_utc_exclusive": snapshot["requested_window"]["end_utc_exclusive"],
    }


def csv_rows(snapshot):
    context = csv_context(snapshot)
    events = [{
        **context, **event, "services": event["services"], "regions": event["regions"],
        "requested_updates": event["temporal"]["requested_updates"], "active_observed": event["temporal"]["active_now"],
        "future_maintenance": event["temporal"]["future_maintenance"],
        "source_id": event["source_ref"]["source_id"], "observed_at_utc": event["source_ref"]["observed_at_utc"],
        "details_json": complete_event(snapshot, event),
    } for event in snapshot["events"]]
    resources = [{
        **context, **resource, "source_id": resource["source_ref"]["source_id"],
        "observed_at_utc": resource["source_ref"]["observed_at_utc"], "details_json": complete_resource(snapshot, resource),
    } for resource in snapshot["impacted_resources"]]
    return events, resources


def safe_script_json(value):
    return json_text(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def update_entries(record):
    """Yield ((impact, region, update) indices, entry) for each published update that carries summary text, in record order."""
    props = record.get("properties") if isinstance(record, dict) else None
    impact = props.get("impact") if isinstance(props, dict) else None
    for i, item in enumerate(impact if isinstance(impact, list) else []):
        regions = item.get("impactedRegions") if isinstance(item, dict) else None
        for j, region in enumerate(regions if isinstance(regions, list) else []):
            updates = region.get("updates") if isinstance(region, dict) else None
            for k, entry in enumerate(updates if isinstance(updates, list) else []):
                if isinstance(entry, dict) and isinstance(entry.get("summary"), str):
                    yield (i, j, k), entry


def update_key(entry):
    return json_text(entry.get("updateDateTime")), entry["summary"]


def update_history(record):
    """Distinct published updates (time and text) of one restored event record across its regions, newest first."""
    found, seen = [], set()
    for position, entry in update_entries(record):
        key = update_key(entry)
        if key not in seen:
            seen.add(key)
            found.append((clock_key(entry.get("updateDateTime")), len(found), position, key))
    found.sort(key=lambda item: (item[0] is None, -(item[0] or 0), item[1]))
    return [(position, key) for _, _, position, key in found]


def condensed_html_record(restored, omitted):
    """The event record for the HTML page: omitted update texts become explicit markers, repeats are written once."""
    keys = {key for _, key in omitted}
    record = copy.deepcopy(restored)
    for _, entry in update_entries(record):
        if update_key(entry) in keys:
            entry["summary"] = {NOT_IN_HTML: format(len(entry["summary"]), ",") + " characters; the complete text is in the JSON file"}
    return compact_record(record, guard=False)[0]


def source_receipt(source):
    """A source receipt without its accepted record bodies, which the JSON already holds once."""
    return {key: value for key, value in source.items() if key != "pages"} | {
        "pages": [{
            **{key: value for key, value in page.items() if key != "response"},
            "response_metadata": {key: value for key, value in page["response"].items() if key != "value"}
            if isinstance(page.get("response"), dict) else page.get("response"),
        } for page in source["pages"]],
    }


def html_inputs(snapshot):
    """Per event: its stored source record text, verbatim flag, restored record, update history and JSON location."""
    indices = {source["source_id"]: index for index, source in enumerate(snapshot["sources"])}
    if len(indices) != len(snapshot["sources"]):
        raise EvidenceError("ambiguous_source_reference", "Source IDs must be unique for exact report references.", "artifact_encoding")
    inputs = []
    for event in snapshot["events"]:
        ref = event["source_ref"]
        stored = source_record(snapshot, ref)
        verbatim = record_is_verbatim(snapshot, ref)
        restored = stored if verbatim else restore_record(stored)
        inputs.append({
            "stored_json": json_text(stored), "verbatim": verbatim, "restored": restored,
            "history": update_history(restored), "condensed": {},
            "json_pointer": "/sources/%d/pages/%d/response/value/%d" % (indices[ref["source_id"]], ref["page"] - 1, ref["record_index"]),
        })
    return inputs


def updates_in_html(item, limit):
    count = len(item["history"])
    return count if limit is None or item["verbatim"] else min(limit, count)


def html_disclosure(snapshot, inputs, limit):
    shortened, total, shown = [], 0, 0
    for event, item in zip(snapshot["events"], inputs):
        count, kept = len(item["history"]), updates_in_html(item, limit)
        total += count
        shown += kept
        if kept < count:
            shortened.append({
                "event_key": event["event_key"], "tracking_id": event["tracking_id"], "updates": count,
                "update_texts_in_html": kept, "update_texts_only_in_json": count - kept, "json_pointer": item["json_pointer"],
            })
    return {
        "target_bytes": HTML_TARGET_BYTES,
        "update_texts": "latest_per_event" if shortened else "complete",
        "latest_updates_per_event": limit if shortened else None,
        "events_with_update_history": sum(bool(item["history"]) for item in inputs),
        "updates": total, "update_texts_in_html": shown, "update_texts_only_in_json": total - shown,
        "events_with_update_texts_only_in_json": len(shortened),
        "counting": "An update is one distinct published update (updateDateTime and text) of an event across all its impacted regions.",
        "complete_text": "Every update text stays in this JSON, in each event's source record at properties.impact[].impactedRegions[].updates[].summary; json_pointer locates each shortened event.",
        "html_marker": "The HTML page replaces an omitted update text with {\"" + NOT_IN_HTML + "\": \"<n> characters; the complete text is in the JSON file\"}.",
        "events": shortened,
    }


def render_html(snapshot, branding, snapshot_name=SNAPSHOT_FILE_FALLBACK, inputs=None, limit=None, disclosure=None):
    shared = len(CSV_CONTEXT_FIELDS)
    if EVENT_CSV_FIELDS[-1] != "details_json" or RESOURCE_CSV_FIELDS[-1] != "details_json" or EVENT_CSV_FIELDS[:shared] != CSV_CONTEXT_FIELDS or RESOURCE_CSV_FIELDS[:shared] != CSV_CONTEXT_FIELDS:
        raise EvidenceError("invalid_csv_render_contract", "Shared context columns must lead and complete CSV details must remain the final column in the render contract.", "artifact_encoding")
    inputs = html_inputs(snapshot) if inputs is None else inputs
    disclosure = html_disclosure(snapshot, inputs, limit) if disclosure is None else disclosure
    event_rows, resource_rows = csv_rows(snapshot)
    context = csv_context(snapshot)
    model = {
        "context": {key: snapshot[key] for key in ("schema_version", "provenance", "client_name", "subscription_id", "reference_utc", "requested_window", "collection_observed_utc", "observed_last_update_extent", "source_query", "coverage", "record_encoding") if key in snapshot},
        "report_html": {key: value for key, value in disclosure.items() if key != "events"} | {"json_file": snapshot_name},
        "summary": summary(snapshot), "events": [], "resources": [], "sources": [],
        "event_csv_fields": EVENT_CSV_FIELDS, "resource_csv_fields": RESOURCE_CSV_FIELDS,
        "csv_context": [csv_cell(context[field]) for field in CSV_CONTEXT_FIELDS],
    }
    # Each record is embedded once as its exact Python JSON text: the page parses it to display and exports it unchanged.
    for event, row, item in zip(snapshot["events"], event_rows, inputs):
        kept = updates_in_html(item, limit)
        if kept == len(item["history"]):
            source_json = item["stored_json"]
        else:
            if kept not in item["condensed"]:
                item["condensed"][kept] = json_text(condensed_html_record(item["restored"], item["history"][kept:]))
            source_json = item["condensed"][kept]
        model["events"].append({
            "record_json": json_text(event), "source_record_json": source_json,
            "csv_cells": [csv_cell(row.get(field)) for field in EVENT_CSV_FIELDS[shared:-1]],
            "history": [list(position) for position, _ in item["history"]], "history_in_html": kept,
            "json_pointer": item["json_pointer"], **({"verbatim": True} if item["verbatim"] else {}),
        })
    for resource, row in zip(snapshot["impacted_resources"], resource_rows):
        model["resources"].append({
            "record_json": json_text(resource), "source_record_json": json_text(source_record(snapshot, resource["source_ref"])),
            "csv_cells": [csv_cell(row.get(field)) for field in RESOURCE_CSV_FIELDS[shared:-1]],
        })
    for source in snapshot["sources"]:
        model["sources"].append({"receipt_json": json_text(source_receipt(source))})
    return (
        HTML_TEMPLATE.replace("__CLIENT_NAME__", html.escape(snapshot["client_name"], quote=True))
        .replace("__COMPANY_LOGO__", branding)
        .replace("__UI_MODEL_JSON__", safe_script_json(model))
    )


def report_plan(snapshot, branding, snapshot_name=SNAPSHOT_FILE_FALLBACK):
    """Every update text goes into the HTML when the page fits HTML_TARGET_BYTES; otherwise only the latest few per event."""
    inputs = html_inputs(snapshot)
    longest = max((len(item["history"]) for item in inputs), default=0)
    for limit in (None, *(limit for limit in HTML_UPDATE_LIMITS if limit < longest)):
        disclosure = html_disclosure(snapshot, inputs, limit)
        markup = render_html(snapshot, branding, snapshot_name, inputs, limit, disclosure)
        if len(markup.encode("utf-8")) <= HTML_TARGET_BYTES:
            break
    return disclosure, markup


def artifact_directory():
    try:
        cwd = Path.cwd()
        root = cwd.resolve(strict=True)
        linked = any(part.is_symlink() or getattr(part, "is_junction", lambda: False)() for part in (cwd, *cwd.parents))
    except (OSError, RuntimeError) as exc:
        raise EvidenceError("unsafe_artifact_root", "Runtime cwd must resolve to an existing directory.", "artifact_storage") from exc
    if root == Path(root.anchor) or not root.is_dir() or linked:
        raise EvidenceError("unsafe_artifact_root", "Root directories and symlink/junction cwd ancestors are forbidden.", "artifact_storage")
    if OUTPUT_DIRECTORY != "service-health-reports":
        raise EvidenceError("unsafe_artifact_directory", "Only the fixed service-health-reports child is allowed.", "artifact_storage")
    directory = root / OUTPUT_DIRECTORY
    if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)() or directory.resolve() != directory:
        raise EvidenceError("unsafe_artifact_directory", "Output folder is a link/junction or escapes the actual cwd.", "artifact_storage")
    return root, directory


SUFFIXES = {
    "report_path": ".html", "snapshot_path": "-snapshot.json",
    "events_csv_path": "-events.csv", "resources_csv_path": "-impacted-resources.csv",
}


def sharing_fields(root, paths):
    result = {"sharing_mode": "local_files_only", "http_verified": False}
    match = re.fullmatch(r"/(?:root/sreagent|usr)/terminalRoot/tmp/ThreadFiles/([0-9a-fA-F-]{36})", root.as_posix())
    if match is None:
        return result
    try:
        if str(UUID(match[1])) != match[1].lower():
            return result
    except ValueError:
        return result
    if set(paths) != set(SUFFIXES):
        raise EvidenceError("unsafe_sharing_path", "Exactly the four generated artifacts are required.", "artifact_storage")
    stem = paths["report_path"].name.removesuffix(".html")
    if re.fullmatch(r"(?:service-health|simulated-service-health)-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}", stem) is None:
        raise EvidenceError("unsafe_sharing_path", "Native aliases require this tool's generated filenames.", "artifact_storage")
    for key, suffix in SUFFIXES.items():
        path = paths[key]
        if path.parent != root / OUTPUT_DIRECTORY or path.name != stem + suffix:
            raise EvidenceError("unsafe_sharing_path", "Native aliases must point to one guarded run under the actual runtime cwd.", "artifact_storage")
        result[key.removesuffix("_path") + "_url"] = "/api/files/tmp/ThreadFiles/" + match[1] + "/" + OUTPUT_DIRECTORY + "/" + quote(path.name, safe="")
    result["sharing_mode"] = "native_ui"
    return result


def report_envelope(snapshot, root, paths):
    return budget_response({
        "status": "partial" if snapshot["coverage"]["status"] == "partial" else "ok",
        "operation": "report", "artifact_status": "written", "provenance": snapshot["provenance"],
        "reference_utc": snapshot["reference_utc"], "requested_window": snapshot["requested_window"],
        "source_query_start_utc": snapshot["source_query"]["query_start_utc"],
        "historical_completeness": "not_proven", "newness": "not_established",
        "empty_source_validation_only": snapshot["coverage"]["event_source_successful_empty"],
        "summary": summary(snapshot), **{key: str(path) for key, path in paths.items()},
        **sharing_fields(root, paths),
    })


def prepare_artifacts(snapshot, branding, snapshot_name=SNAPSHOT_FILE_FALLBACK):
    disclosure, markup = report_plan(snapshot, branding, snapshot_name)
    # The JSON records what the HTML page leaves out, with the same counts the page shows.
    snapshot["report_html"] = disclosure
    text = json_text(snapshot) + "\n"
    if json.loads(text) != snapshot:
        raise EvidenceError("json_round_trip_failed", "Complete source-qualified JSON failed its round-trip check.", "artifact_encoding")
    document = text.encode("utf-8")
    event_rows, resource_rows = csv_rows(snapshot)
    files = {
        "snapshot_path": document,
        "report_path": markup.encode("utf-8"),
        "events_csv_path": csv_document(event_rows, EVENT_CSV_FIELDS).encode("utf-8-sig"),
        "resources_csv_path": csv_document(resource_rows, RESOURCE_CSV_FIELDS).encode("utf-8-sig"),
    }
    if any(len(data) > ARTIFACT_BYTES for data in files.values()):
        raise EvidenceError("artifact_size_exceeded", "A complete plain artifact exceeds 4800000 bytes. No file was written, no records/window were dropped and no ZIP/Blob substitute was created.", "artifact_storage")
    return files


def write_report(snapshot, branding):
    root, directory = artifact_directory()
    prefix = "simulated-service-health" if snapshot["provenance"] == "SIMULATED" else "service-health"
    stem = prefix + "-" + snapshot["reference_utc"].replace("-", "").replace(":", "") + "-" + uuid4().hex[:12]
    paths = {key: directory / (stem + suffix) for key, suffix in SUFFIXES.items()}
    result = report_envelope(snapshot, root, paths)
    files = prepare_artifacts(snapshot, branding, paths["snapshot_path"].name)
    temporary, written = [], []
    try:
        directory.mkdir(exist_ok=True)
        if artifact_directory()[1] != directory or not directory.is_dir() or directory.resolve(strict=True) != directory:
            raise EvidenceError("unsafe_artifact_directory", "Output folder changed during creation.", "artifact_storage")
        for key, data in files.items():
            if paths[key].exists() or paths[key].is_symlink():
                raise EvidenceError("artifact_collision", "A generated path already exists; no overwrite is allowed.", "artifact_storage")
            fd, filename = tempfile.mkstemp(prefix=stem + "-", suffix=".tmp", dir=directory)
            pending = Path(filename)
            temporary.append(pending)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pending, paths[key])
            temporary.remove(pending)
            written.append(paths[key])
        if any(path.read_bytes() != files[key] for key, path in paths.items()):
            raise EvidenceError("artifact_readback_failed", "Written artifact bytes differ from the complete prepared documents.", "artifact_storage")
    except (OSError, EvidenceError) as exc:
        failed = []
        for path in temporary + written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                failed.append(path.name)
        if failed:
            raise EvidenceError("artifact_cleanup_failed", "Artifact write failed and generated-file cleanup also failed; inspect: " + ", ".join(failed), "artifact_storage") from exc
        if isinstance(exc, EvidenceError):
            raise
        raise EvidenceError("artifact_write_failed", "Atomic artifact write/readback failed; this run's partial files were removed.", "artifact_storage") from exc
    return result


def main(operation: str = "report", period: str = "auto", start_utc: str = "", end_utc: str = "",
         view: str = "summary", event_type: str = "all", state: str = "all", time_scope: str = "all",
         search: str = "", limit: int = 10, offset: int = 0):
    """Runtime entry point. No live fixture, environment override or arbitrary path input."""
    try:
        reference = utc_now().replace(microsecond=0)
        params = parameters(operation, period, start_utc, end_utc, view, event_type, state, time_scope, search, limit, offset, reference)
        config = configuration()
        branding = logo_markup()
        if operation == "report":
            artifact_directory()
        reader = NativeReader(config)
        try:
            snapshot = collect(reader, config, params, reference)
        finally:
            reader.close()
        if operation == "report":
            return write_report(snapshot, branding)
        return query_snapshot(snapshot, params)
    except EvidenceError as exc:
        return budget_response({"status": "error", "operation": operation if operation in ("report", "query") else "invalid", "error": exc.document()})
