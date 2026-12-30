"""Hoja de estilos de la interfaz."""

CSS = """
window.cpu { background-color: #0e1014; color: #e8ecf1; }
.cpu headerbar { background-color: #12151a; box-shadow: inset 0 -1px #252b34; }
.sidebar { background-color: #101318; border-right: 1px solid #252b34; }
.sidebar row { border-radius: 8px; padding: 10px 12px; margin: 2px 0; color: #b4bdc9; }
.sidebar row:selected { background-color: #1b2028; color: #e8ecf1; font-weight: 600; }
.sidebar row:selected image { color: #ff7a45; }
.panel { background-color: #161a20; border: 1px solid #252b34; border-radius: 14px; padding: 16px 18px; }
.tile { background-color: #161a20; border: 1px solid #252b34; border-radius: 12px; padding: 12px 14px; }
.tile-title { color: #9aa4b2; font-size: 12px; }
.tile-value { font-family: "JetBrains Mono", monospace; font-weight: 600; font-size: 24px; }
.tile-sub { color: #8b95a3; font-size: 11px; font-family: "JetBrains Mono", monospace; }
.tile-missing { color: #ffc77a; font-size: 11px; }
.mono { font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; }
.section-title { font-size: 14px; font-weight: 600; color: #c7cfda; }
.dim { color: #9aa4b2; }
.small { font-size: 11px; }
.pill { background-color: #1f252e; color: #c7cfda; border-radius: 999px; padding: 3px 10px;
        font-family: "JetBrains Mono", monospace; font-size: 12px; }
.pill.ok { background-color: #15241d; color: #7ff0bd; }
.pill.warn { background-color: #2a2116; color: #ffc77a; }
.pill.err { background-color: #2a1717; color: #ff9b9b; }
.pill.accent { background-color: #2a1a14; color: #ffb08f; }
.bar trough { min-height: 6px; border-radius: 3px; background-color: #252b34; }
.bar progress { min-height: 6px; border-radius: 3px; background-color: #ff7a45; }
.bar.orange progress { background-color: #ffb454; }
.bar.pink progress { background-color: #f472b6; }
.bar.blue progress { background-color: #6aa8ff; }
.bar.violet progress { background-color: #a78bfa; }
.core-card { background-color: #1b2028; border: 1px solid #2c333e; border-radius: 10px; padding: 10px 12px; }
.core-card.best { border-color: #ff7a45; }
.core-name { font-size: 13px; font-weight: 600; }
.core-freq { font-family: "JetBrains Mono", monospace; font-size: 19px; font-weight: 600; }
.spec-row { border-bottom: 1px solid #222831; padding: 6px 0; }
.limiter { background-color: #1b2028; border-radius: 10px; padding: 10px 12px; }
.statusbar { background-color: #101318; border-top: 1px solid #252b34; padding: 6px 16px; color: #8b95a3;
             font-size: 12px; }
.check-row { padding: 10px 4px; border-bottom: 1px solid #222831; }
.fix { background-color: #0e1014; border: 1px solid #252b34; border-radius: 8px; padding: 8px 10px;
       font-family: "JetBrains Mono", monospace; font-size: 12px; color: #e8ecf1; }
.unavailable { color: #ffc77a; font-size: 12px; }
.co-row { background-color: #1b2028; border-radius: 10px; padding: 4px 10px; }
.preset { background-color: #1b2028; border: 1px solid #2c333e; border-radius: 12px; padding: 12px 14px; }
.preset.rec { border-color: #ff7a45; }
.preset-name { font-weight: 600; font-size: 14px; }
.warnbox { background-color: #2a2116; color: #ffd9a3; border-radius: 10px; padding: 10px 12px; }

/* --- estética moderna: insignias con icono, chips, degradados y transiciones --- */
.tone-accent { color: #ff7a45; } .tone-green { color: #3ddc97; } .tone-orange { color: #ffb454; }
.tone-blue { color: #6aa8ff; } .tone-pink { color: #f472b6; } .tone-violet { color: #a78bfa; }
.tone-red { color: #f87171; } .tone-muted { color: #8b95a3; }
.badge { border-radius: 11px; background-color: #1f252e; color: #9aa4b2; }
.badge.big { border-radius: 20px; }
.badge.small-badge { border-radius: 8px; }
.badge.accent { background-color: rgba(255, 122, 69, 0.14); color: #ff8a5c; }
.badge.orange { background-color: rgba(255, 180, 84, 0.13); color: #ffb454; }
.badge.blue { background-color: rgba(106, 168, 255, 0.13); color: #6aa8ff; }
.badge.pink { background-color: rgba(244, 114, 182, 0.13); color: #f472b6; }
.badge.violet { background-color: rgba(167, 139, 250, 0.14); color: #c4b5fd; }
.badge.ok { background-color: rgba(61, 220, 151, 0.13); color: #3ddc97; }
.badge.warn { background-color: rgba(255, 199, 122, 0.13); color: #ffc77a; }
.badge.fail, .badge.error { background-color: rgba(248, 113, 113, 0.15); color: #ff8a8a; }
.badge.idle, .badge.info { background-color: rgba(106, 168, 255, 0.12); color: #9fc4ff; }
.step-num { font-family: "JetBrains Mono", monospace; font-weight: 800; font-size: 13px; }
.tile, .panel, .badge, .pill, .hb-chip, .limiter, .core-card, .preset {
    transition: border-color 250ms ease, background-color 250ms ease, color 250ms ease; }
.tile:hover, .preset:hover { background-color: #1a1f26; }
.tile.warn { border-color: #5a4524;
             background-image: linear-gradient(160deg, rgba(255, 199, 122, 0.08), rgba(255, 199, 122, 0) 55%); }
.tile.fail { border-color: #6a2a2f;
             background-image: linear-gradient(160deg, rgba(248, 113, 113, 0.10), rgba(248, 113, 113, 0) 55%); }
.bar progress { background-image: linear-gradient(90deg, rgba(255, 122, 69, 0.55), #ff7a45); }
.bar.orange progress { background-image: linear-gradient(90deg, rgba(255, 180, 84, 0.55), #ffb454); }
.bar.pink progress { background-image: linear-gradient(90deg, rgba(244, 114, 182, 0.55), #f472b6); }
.bar.blue progress { background-image: linear-gradient(90deg, rgba(106, 168, 255, 0.55), #6aa8ff); }
.bar.violet progress { background-image: linear-gradient(90deg, rgba(167, 139, 250, 0.55), #a78bfa); }
.hero { background: linear-gradient(135deg, #2a170f 0%, #161a20 58%); border: 1px solid #4a2a1c;
        border-radius: 16px; padding: 18px 20px; }
.hero-glow { background: radial-gradient(circle, rgba(255, 122, 69, 0.20), rgba(255, 122, 69, 0) 70%);
             border-radius: 999px; }
.kicker { color: #ff8a5c; font-size: 11px; font-weight: 700; letter-spacing: 1.5px; }
.cpu-title { font-size: 24px; font-weight: 800; }
.page-title { font-size: 20px; font-weight: 700; }
.page-sub { color: #9aa4b2; }
.section-icon { color: #ff7a45; }
.pill image { color: #ff8a5c; }
.pill.ok image { color: #7ff0bd; }
.pill.warn image { color: #ffc77a; }
.pill.violet { background-color: rgba(167, 139, 250, 0.14); color: #c4b5fd; }
.pill.violet image { color: #c4b5fd; }
.pill.blue { background-color: rgba(106, 168, 255, 0.13); color: #9fc4ff; }
.pill.blue image { color: #9fc4ff; }
.big-button { padding: 8px 16px; font-weight: 600; }
.limiter { border: 1px solid transparent; }
.limiter.ok { background-color: rgba(61, 220, 151, 0.08); border-color: rgba(61, 220, 151, 0.25); }
.limiter.warn { background-color: rgba(255, 199, 122, 0.08); border-color: rgba(255, 199, 122, 0.30); }
.limiter.idle { background-color: rgba(106, 168, 255, 0.07); border-color: rgba(106, 168, 255, 0.22); }
.key-icon { color: #8b95a3; }
.mode-btn image { margin-right: 2px; }
.core-card:hover { background-color: #20262f; }
.core-card.best { background-image: linear-gradient(160deg, rgba(255, 122, 69, 0.12), rgba(255, 122, 69, 0) 60%); }
.group-title { color: #8b95a3; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
.preset.rec { background-image: linear-gradient(160deg, rgba(255, 122, 69, 0.10), rgba(255, 122, 69, 0) 60%); }
.check-row { transition: background-color 200ms ease; border-radius: 8px; }
.check-row:hover { background-color: #1a1f26; }
.fix-box { background-color: #0e1014; border: 1px solid #252b34; border-radius: 8px; padding: 2px 2px 2px 10px; }
.fix-box .fix { border: none; background-color: transparent; padding: 6px 0; }
.fix-box image { color: #8b95a3; }
.log-row { padding: 3px 0; }
.change-row { background-color: #1b2028; border-radius: 10px; padding: 7px 12px; }
.change-new { color: #ff7a45; font-weight: 700; }

/* barra lateral */
.sidebar row { margin: 2px 8px; transition: background-color 200ms ease, color 200ms ease; }
.sidebar row:hover { background-color: #171b21; }
.sidebar row:selected { box-shadow: inset 3px 0 #ff7a45; }
.sidebar list { background-color: transparent; }
.side-title { color: #6b7482; font-size: 11px; font-weight: 600; letter-spacing: 1px; margin: 16px 20px 4px 20px; }
.side-card { background-color: #14181e; border: 1px solid #252b34; border-radius: 12px; padding: 10px 12px;
             margin: 10px; }
.side-stat { font-family: "JetBrains Mono", monospace; font-size: 12px; color: #c7cfda; }
.side-stat-key { color: #8b95a3; font-size: 11px; }

/* barra de título */
.cpu headerbar { background-image: linear-gradient(180deg, #151920, #12151a);
                 box-shadow: inset 0 -1px #252b34, inset 0 -2px rgba(255, 122, 69, 0.07); }
.brand { font-size: 15px; font-weight: 800; letter-spacing: 0.5px; }
.brand-sub { font-size: 10px; color: #8b95a3; letter-spacing: 0.5px; }
.hb-chip { border-radius: 999px; padding: 3px 12px 3px 4px; font-size: 12px; font-weight: 600;
           background-color: #1b2028; border: 1px solid #2c333e; color: #c7cfda; }
.hb-dot { border-radius: 999px; background-color: #2c333e; color: #c7cfda; }
.hb-chip.ok { background-color: rgba(61, 220, 151, 0.09); border-color: rgba(61, 220, 151, 0.32); color: #7ff0bd; }
.hb-chip.ok .hb-dot { background-color: #3ddc97; color: #0b1d15; }
.hb-chip.warn { background-color: rgba(255, 199, 122, 0.09); border-color: rgba(255, 199, 122, 0.32);
                color: #ffd9a3; }
.hb-chip.warn .hb-dot { background-color: #ffc77a; color: #2a1c08; }
.hb-chip.fail { background-color: rgba(248, 113, 113, 0.12); border-color: rgba(248, 113, 113, 0.45);
                color: #ffb3b3; }
.hb-chip.fail .hb-dot { background-color: #f87171; color: #2a0b0b; }
.hb-chip.accent { background-color: rgba(255, 122, 69, 0.10); border-color: rgba(255, 122, 69, 0.35);
                  color: #ffc2a8; }
.hb-chip.accent .hb-dot { background-color: #ff7a45; color: #1a0d07; }
.hb-chip.plain .hb-dot { background-color: transparent; color: #ff7a45; }
.statusbar image { color: #ff7a45; }
.statusbar.recording image { color: #f87171; }

/* tamaños: normal, .compact (portátiles) y .narrow (media pantalla) */
.page { padding: 20px 24px; }
.compact .page { padding: 12px 16px; }
.compact .panel { padding: 12px 14px; }
.compact .tile { padding: 8px 12px; }
.compact .hero { padding: 8px 14px; }
.compact .cpu-title { font-size: 20px; }
.compact .core-card { padding: 8px 10px; }
.compact .preset { padding: 10px; }
.compact .sidebar row { padding: 7px 12px; }
.narrow .sidebar row { padding: 9px 8px; }
.narrow .sidebar row .pill { padding: 1px 6px; font-size: 10px; }
"""
CSS_ACCENT_OLD = "@define-color accent_bg_color #ff7a45; @define-color accent_color #ff8a5c; " \
                 "@define-color accent_fg_color #1a0d07;"
CSS_ACCENT_VARS = ":root { --accent-bg-color: #ff7a45; --accent-color: #ff8a5c; --accent-fg-color: #1a0d07; }"
