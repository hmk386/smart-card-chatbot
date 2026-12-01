"""smart-card-advisor — 순수 단일 챗봇 Streamlit 앱.

사이드바·탭 없이 대화창과 하단 입력창(이미지 첨부 포함)만으로 동작하며,
웜 페이퍼 원장·지갑 팔레트와 딥 포레스트 단일 액센트로 구성했습니다.
Gemini API 키는 프로젝트 루트의 .env(또는 환경변수)에서 자동 로드합니다.
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import pandas as pd
import streamlit as st
from PIL import Image

import chatbot
import engine

BASE_DIR = Path(__file__).resolve().parent

# Warm Paper Ledger & Deep Forest Palette (Matplotlib Chart)
PAPER_CARD = "#FDFBF7"
INK_PRIMARY = "#1F1B16"
INK_SECONDARY = "#5E554A"
INK_MUTED = "#7B7266"
ACCENT_FOREST = "#1B5E43"
CHART_BAR_MUTED = "#CFC7BA"
CHART_GRID = "#E5DDD0"

CARD_TYPE_LABELS = {"credit": "신용", "check": "체크"}
ASSISTANT_AVATAR = ":material/credit_card:"
USER_AVATAR = ":material/person:"

LEDGER_THEME_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Instrument+Sans:wght@400;500;600&family=Noto+Sans+KR:wght@400;500;600&display=swap');

:root {
    --paper-bg: #F7F4EE;
    --paper-card: #FDFBF7;
    --paper-raised: #EFE9DF;
    --paper-track: #E5DDD0;

    --ink-primary: #1F1B16;
    --ink-secondary: #5E554A;
    --ink-muted: #7B7266;

    --line-quiet: rgba(31, 27, 22, 0.08);
    --line-strong: rgba(31, 27, 22, 0.14);
    --line-dashed: rgba(31, 27, 22, 0.18);

    --accent: #1B5E43;
    --on-accent: #FDFBF7;

    --warn: #A14A14;
    --warn-soft: rgba(161, 74, 20, 0.08);

    --radius-sm: 6px;
    --radius-md: 12px;
    --radius-lg: 16px;
    --radius-card: 20px;

    --shadow-card: 0 1px 2px rgba(31, 27, 22, 0.05);
    --shadow-plate: 0 4px 12px rgba(31, 27, 22, 0.10);
    --shadow-composer: 0 4px 16px rgba(31, 27, 22, 0.06);

    --font-sans: "Instrument Sans", "Noto Sans KR", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace;
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
}

@supports (corner-shape: squircle) {
    :root {
        --radius-sm: 10px;
        --radius-md: 18px;
        --radius-lg: 24px;
        --radius-card: 30px;
    }
}

/* 1. Canvas & Global Typography Override (beats Streamlit Source Sans defaults) */
html, body,
[data-testid="stAppViewContainer"],
[data-testid="stApp"],
[data-testid="stMain"],
[data-testid="stMarkdownContainer"],
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] td,
[data-testid="stMarkdownContainer"] th,
[data-testid="stExpander"],
[data-testid="stChatInput"] textarea {
    font-family: var(--font-sans) !important;
    color: var(--ink-primary);
    word-break: keep-all;
    overflow-wrap: break-word;
    -webkit-font-smoothing: antialiased;
}

html, body,
[data-testid="stAppViewContainer"],
[data-testid="stApp"],
[data-testid="stMain"] {
    background-color: var(--paper-bg) !important;
    font-size: 15.5px;
    line-height: 1.7;
    letter-spacing: 0;
}

[data-testid="stHeader"] {
    background: transparent !important;
}

[data-testid="stDecoration"],
[data-testid="stSidebar"],
[data-testid="collapsedControl"],
footer {
    display: none !important;
}

.block-container,
[data-testid="stMainBlockContainer"] {
    max-width: 820px !important;
    padding: 24px 24px 108px 24px !important;
}

/* Pure numeric mono span (never wraps Korean prose) */
.ska-num {
    font-family: var(--font-mono) !important;
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.01em;
}

/* 2. Quiet Header & Signature Wallet Cap Strip */
.ska-header {
    padding: 4px 0 16px 0;
    margin-bottom: 24px;
    border-bottom: 1px dashed var(--line-dashed);
}

.ska-header-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
}

.ska-brand {
    display: inline-flex;
    align-items: center;
    gap: 10px;
}

.ska-brand-icon {
    width: 20px;
    height: 20px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: var(--ink-primary);
    flex-shrink: 0;
}

.ska-wordmark {
    display: inline-flex;
    align-items: baseline;
    gap: 8px;
    font-family: var(--font-sans) !important;
    font-size: 20px;
    font-weight: 600;
    line-height: 1.2;
    letter-spacing: 0;
    color: var(--ink-primary);
}

.ska-mode-note {
    font-size: 12px;
    font-weight: 500;
    color: var(--warn);
}

.ska-wallet-strip {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px 20px;
    margin-top: 12px;
    font-size: 13.5px;
    line-height: 1.45;
    color: var(--ink-secondary);
}

.ska-wallet-item {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-variant-numeric: tabular-nums;
}

.ska-cap-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    flex-shrink: 0;
}

.ska-cap-dot--ok {
    background: var(--accent);
}

.ska-cap-dot--warn {
    background: var(--warn);
}

/* 3. Chat Stream (Squircle Surfaces & Optical Text-to-Box Balance) */
@keyframes skaEnter {
    from {
        opacity: 0;
        transform: translateY(6px);
    }
    to {
        opacity: 1;
        transform: translateY(0);
    }
}

[data-testid="stChatMessage"] {
    background: var(--paper-card) !important;
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-card) !important;
    corner-shape: squircle;
    box-shadow: var(--shadow-card);
    padding: 22px !important;
    margin-bottom: 16px;
    gap: 16px;
    align-items: flex-start;
    animation: skaEnter 260ms var(--ease) both;
}

[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]),
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) {
    background: var(--paper-raised) !important;
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-lg) !important;
    corner-shape: squircle;
    box-shadow: none;
    width: fit-content !important;
    max-width: 78% !important;
    margin-left: auto !important;
    padding: 10px 18px 10px 12px !important;
    margin-bottom: 14px;
    gap: 10px;
    align-items: center !important;
}

[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageContent"],
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stVerticalBlock"],
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stElementContainer"],
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stMarkdownContainer"] {
    display: flex !important;
    align-items: center !important;
    padding: 0 !important;
    margin: 0 !important;
    gap: 0 !important;
    min-height: 0 !important;
    flex: 0 1 auto !important;
}

[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageContent"] p {
    margin: 0 !important;
    padding: 0 !important;
    font-size: 15px;
    line-height: 1.35 !important;
}

[data-testid="stChatMessageAvatarAssistant"],
[data-testid="stChatMessageAvatarUser"],
[data-testid="stChatMessageAvatarCustom"] {
    background-color: var(--paper-raised) !important;
    color: var(--ink-primary) !important;
    border: 1px solid var(--line-strong) !important;
    border-radius: var(--radius-md) !important;
    corner-shape: squircle;
    width: 36px !important;
    height: 36px !important;
    min-width: 36px !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
}

[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageAvatarCustom"] {
    background-color: var(--paper-card) !important;
    color: var(--ink-secondary) !important;
    width: 32px !important;
    height: 32px !important;
    min-width: 32px !important;
}

[data-testid="stChatMessageContent"] {
    color: var(--ink-primary);
    font-size: 15.5px;
    font-weight: 400;
    line-height: 1.7;
    font-variant-numeric: tabular-nums;
    min-width: 0;
    padding: 0 !important;
    margin: 0 !important;
    overflow: visible !important;
}

[data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :last-child [data-testid="stMarkdownContainer"] {
    margin-bottom: 0 !important;
}

[data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :last-child [data-testid="stMarkdownContainer"] > :last-child {
    margin-bottom: 0 !important;
}

[data-testid="stChatMessage"]:not(:has([aria-label="Chat message from user"])) [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :first-child [data-testid="stMarkdownContainer"] > p:first-child {
    margin-top: -5px !important;
}

[data-testid="stChatMessage"]:not(:has([aria-label="Chat message from user"])) [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :last-child [data-testid="stMarkdownContainer"] > p:last-child,
[data-testid="stChatMessage"]:not(:has([aria-label="Chat message from user"])) [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :last-child [data-testid="stMarkdownContainer"] > ul:last-child,
[data-testid="stChatMessage"]:not(:has([aria-label="Chat message from user"])) [data-testid="stChatMessageContent"] [data-testid="stVerticalBlock"] > :last-child [data-testid="stMarkdownContainer"] > ol:last-child {
    margin-bottom: -7px !important;
}

[data-testid="stChatMessageContent"] p {
    color: var(--ink-primary);
    margin: 0 0 10px 0;
}

[data-testid="stChatMessageContent"] p:last-child {
    margin-bottom: 0 !important;
}

[data-testid="stChatMessageContent"] h3,
[data-testid="stChatMessageContent"] h4 {
    font-family: var(--font-sans) !important;
    font-size: 15.5px;
    font-weight: 500;
    color: var(--ink-primary);
    letter-spacing: 0;
    margin: 16px 0 8px 0;
}

[data-testid="stChatMessageContent"] strong {
    font-weight: 500;
    color: var(--ink-primary);
}

[data-testid="stChatMessageContent"] code {
    font-family: var(--font-mono) !important;
    background: var(--paper-raised);
    color: var(--ink-primary);
    border-radius: var(--radius-sm);
    corner-shape: squircle;
    padding: 2px 7px;
    font-size: 13px;
}

/* Clean Markdown tables (if LLM outputs any) */
[data-testid="stChatMessageContent"] table:not(.ska-table) {
    width: 100%;
    border-collapse: collapse;
    margin: 12px 0;
    font-size: 13.5px;
    font-variant-numeric: tabular-nums;
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-md);
    corner-shape: squircle;
    overflow: hidden;
}

[data-testid="stChatMessageContent"] table:not(.ska-table) th {
    background: var(--paper-raised);
    color: var(--ink-secondary);
    font-weight: 500;
    text-align: left;
    padding: 10px 14px;
    white-space: nowrap;
    border-bottom: 1px solid var(--line-strong);
}

[data-testid="stChatMessageContent"] table:not(.ska-table) td {
    padding: 10px 14px;
    border-bottom: 1px solid var(--line-quiet);
}

/* 4. Product Moments: Physical Card Plates, Receipt Block & Cap Ledger */
.ska-divider {
    border: 0;
    border-top: 1px dashed var(--line-dashed);
    margin: 20px 0;
}

.ska-section-label {
    font-size: 13.5px;
    font-weight: 500;
    color: var(--ink-secondary);
    letter-spacing: 0;
    margin: 20px 0 12px 0;
}

.ska-card-row {
    display: grid;
    grid-template-columns: 148px minmax(0, 1fr);
    gap: 24px;
    align-items: center;
}

@media (max-width: 600px) {
    .ska-card-row {
        grid-template-columns: 1fr;
        gap: 14px;
    }
}

.ska-plate-box {
    width: 148px;
    aspect-ratio: 1.586 / 1;
    border-radius: var(--radius-md);
    corner-shape: squircle;
    overflow: hidden;
    background: var(--paper-raised);
    box-shadow: var(--shadow-plate);
    border: 1px solid var(--line-quiet);
}

.ska-plate-img {
    width: 100% !important;
    height: 100% !important;
    object-fit: cover !important;
    display: block;
}

.ska-rec-kicker {
    font-size: 12.5px;
    font-weight: 400;
    color: var(--ink-muted);
    margin-bottom: 4px;
}

.ska-rec-card {
    font-size: 17px;
    font-weight: 500;
    line-height: 1.3;
    color: var(--ink-primary);
    margin-bottom: 8px;
}

.ska-rec-figure {
    font-size: 30px;
    font-weight: 500;
    line-height: 1.15;
    color: var(--accent);
    margin-bottom: 10px;
}

.ska-rec-unit {
    font-family: var(--font-sans) !important;
    font-size: 18px;
    font-weight: 500;
    margin-left: 2px;
}

.ska-rec-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    font-size: 13.5px;
    line-height: 1.5;
    color: var(--ink-secondary);
}

.ska-rec-meta strong {
    font-weight: 500;
    color: var(--ink-primary);
}

.ska-ledger-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
}

.ska-ledger-title {
    font-size: 16px;
    font-weight: 500;
    line-height: 1.3;
    color: var(--ink-primary);
}

.ska-ledger-meta {
    font-size: 12.5px;
    color: var(--ink-muted);
}

.ska-gauge-row {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
    font-size: 13.5px;
}

.ska-gauge-val {
    font-weight: 500;
    color: var(--ink-primary);
}

.ska-gauge-pct--ok {
    font-size: 12.5px;
    font-weight: 500;
    color: var(--accent);
}

.ska-gauge-pct--warn {
    font-size: 12.5px;
    font-weight: 500;
    color: var(--warn);
}

.ska-gauge-track {
    width: 100%;
    height: 8px;
    background: var(--paper-track);
    border-radius: var(--radius-sm);
    corner-shape: squircle;
    overflow: hidden;
    margin-bottom: 10px;
}

.ska-gauge-fill {
    height: 100%;
    border-radius: var(--radius-sm);
    corner-shape: squircle;
}

.ska-gauge-fill--ok {
    background: var(--accent);
}

.ska-gauge-fill--warn {
    background: var(--warn);
}

.ska-perf-line {
    font-size: 13.5px;
    line-height: 1.5;
    color: var(--ink-secondary);
}

.ska-callout {
    margin-top: 10px;
    padding: 10px 14px;
    border-radius: var(--radius-md);
    corner-shape: squircle;
    font-size: 13px;
    line-height: 1.5;
}

.ska-callout--warn {
    background: var(--warn-soft);
    border: 1px solid rgba(161, 74, 20, 0.22);
    color: var(--ink-primary);
}

.ska-callout--info {
    background: var(--paper-raised);
    border: 1px solid var(--line-quiet);
    color: var(--ink-secondary);
}

/* 5. Compact Stat Cards (Squircle Rhythm & Balanced Proportions) */
.ska-stat-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px;
    margin-bottom: 20px;
}

@media (max-width: 640px) {
    .ska-stat-grid {
        grid-template-columns: 1fr;
    }
}

.ska-stat-card {
    background: var(--paper-bg);
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-lg);
    corner-shape: squircle;
    padding: 16px 20px;
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.ska-stat-label {
    font-size: 12.5px;
    font-weight: 400;
    line-height: 1.3;
    color: var(--ink-secondary);
}

.ska-stat-value {
    font-size: 22px;
    font-weight: 500;
    line-height: 1.2;
    color: var(--ink-primary);
}

.ska-stat-value--accent {
    color: var(--accent);
}

.ska-stat-delta {
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--ink-muted);
}

.ska-stat-delta--pos {
    color: var(--accent);
}

/* 6. Ranked Category Spend List (Secondary to Main Chart) */
.ska-rank-list {
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin: 8px 0 18px 0;
}

.ska-rank-row {
    display: grid;
    grid-template-columns: 88px 1fr 96px;
    align-items: center;
    gap: 12px;
    font-size: 13.5px;
}

.ska-rank-name {
    color: var(--ink-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.ska-rank-bar-wrap {
    height: 8px;
    background: var(--paper-track);
    border-radius: var(--radius-sm);
    corner-shape: squircle;
    overflow: hidden;
}

.ska-rank-bar {
    height: 100%;
    background: var(--ink-muted);
    border-radius: var(--radius-sm);
    corner-shape: squircle;
}

.ska-rank-bar--top {
    background: var(--accent);
}

.ska-rank-amt {
    font-size: 13.5px;
    color: var(--ink-secondary);
    text-align: right;
    white-space: nowrap;
}

/* 7. Centered TOP 3 Card Strip */
.ska-top3-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
    margin: 8px 0 18px 0;
}

@media (max-width: 600px) {
    .ska-top3-grid {
        grid-template-columns: 1fr;
    }
}

.ska-top3-item {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 10px;
    padding: 18px 16px;
    background: var(--paper-bg);
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-lg);
    corner-shape: squircle;
}

.ska-top3-item .ska-plate-box {
    width: 132px;
}

.ska-top3-rank {
    font-size: 12.5px;
    color: var(--accent);
    font-weight: 500;
}

.ska-top3-name {
    font-size: 13.5px;
    font-weight: 500;
    color: var(--ink-primary);
    line-height: 1.4;
}

/* 8. Warm Paper Ledger Tables (Squircle Frame & Generous Cell Rhythm) */
.ska-table-wrap {
    width: 100%;
    overflow-x: auto;
    border: 1px solid var(--line-quiet);
    border-radius: var(--radius-lg);
    corner-shape: squircle;
    background: var(--paper-card);
    margin: 8px 0 18px 0;
}

.ska-table-wrap table.ska-table,
.ska-table {
    width: 100%;
    border-collapse: collapse;
    margin: 0 !important;
    font-size: 13px;
    line-height: 1.45;
}

.ska-table th {
    background: var(--paper-raised);
    color: var(--ink-secondary);
    font-weight: 500;
    text-align: left;
    padding: 9px 11px;
    white-space: nowrap;
    border-bottom: 1px solid var(--line-strong);
}

.ska-table td {
    padding: 9px 11px;
    color: var(--ink-primary);
    border-bottom: 1px solid var(--line-quiet);
    vertical-align: middle;
}

.ska-table tbody tr:last-child td {
    border-bottom: 0;
}

.ska-table tbody tr:hover {
    background: rgba(31, 27, 22, 0.025);
}

.ska-table .num {
    text-align: right;
    white-space: nowrap;
}

.ska-table .center {
    text-align: center;
    white-space: nowrap;
}

.ska-table .accent {
    color: var(--accent);
    font-weight: 500;
}

.ska-table .muted {
    color: var(--ink-secondary);
}

/* Keep Matplotlib charts completely flat on paper (no plate shadow) */
[data-testid="stImage"] img {
    border-radius: 0 !important;
    box-shadow: none !important;
}

[data-testid="stExpander"] {
    border: 1px solid var(--line-quiet) !important;
    border-radius: var(--radius-lg) !important;
    corner-shape: squircle;
    background: var(--paper-bg) !important;
    margin-top: 14px;
    overflow: hidden;
}

[data-testid="stExpander"] details summary {
    padding: 12px 16px !important;
    font-size: 14px !important;
}

/* 9. Seamless Edge-to-Edge Warm Paper Composer Dock (Squircle Input) */
[data-testid="stBottom"],
[data-testid="stBottom"] > div,
[data-testid="stBottomBlockContainer"] {
    background: var(--paper-bg) !important;
    background-color: var(--paper-bg) !important;
}

[data-testid="stBottom"] {
    border-top: 1px solid var(--line-quiet) !important;
}

[data-testid="stBottomBlockContainer"] {
    border-top: none !important;
    max-width: 820px !important;
    margin: 0 auto !important;
    padding: 12px 24px 20px 24px !important;
}

[data-testid="stChatInput"] > div {
    background: var(--paper-card) !important;
    border: 1px solid var(--line-strong) !important;
    border-radius: var(--radius-lg) !important;
    corner-shape: squircle;
    box-shadow: var(--shadow-composer) !important;
    min-height: 0 !important;
    padding: 5px 8px !important;
    display: flex !important;
    align-items: center !important;
    transition: border-color 140ms var(--ease), box-shadow 140ms var(--ease);
}

[data-testid="stChatInput"] > div > div {
    align-items: center !important;
}

[data-testid="stChatInput"] > div:focus-within {
    border-color: var(--accent) !important;
    box-shadow: 0 0 0 3px rgba(27, 94, 67, 0.12) !important;
}

[data-testid="stChatInput"] textarea {
    font-size: 15px !important;
    line-height: 1.45 !important;
    color: var(--ink-primary) !important;
}

[data-testid="stChatInputSubmitButton"] {
    border-radius: var(--radius-md) !important;
    corner-shape: squircle;
    transition: background-color 140ms var(--ease), color 140ms var(--ease), transform 140ms var(--ease);
}

[data-testid="stChatInputSubmitButton"]:not(:disabled) {
    background-color: var(--accent) !important;
    color: var(--on-accent) !important;
}

[data-testid="stChatInputSubmitButton"]:not(:disabled):hover {
    background-color: #154B35 !important;
}

[data-testid="stChatInputSubmitButton"]:active {
    transform: scale(0.97);
}
</style>"""


def _load_dotenv() -> None:
    """추가 패키지 없이 .env 파일 및 Streamlit Cloud Secrets를 환경변수로 로드합니다."""
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    try:
        for key in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
            if key in st.secrets and not os.environ.get(key):
                os.environ[key] = str(st.secrets[key]).strip()
    except Exception:
        pass


def _configure_korean_font() -> None:
    preferred = ("NanumGothic", "Noto Sans CJK KR", "Malgun Gothic", "AppleGothic")
    available = {f.name for f in fm.fontManager.ttflist}
    for name in preferred:
        if name in available:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def _inject_theme() -> None:
    st.markdown(LEDGER_THEME_CSS, unsafe_allow_html=True)


def _display_card_title(issuer: str, name: str) -> str:
    issuer_clean = (issuer or "").strip()
    name_clean = (name or "").strip()
    short_issuer = issuer_clean.removesuffix("카드")
    if not issuer_clean or issuer_clean in name_clean or (short_issuer and name_clean.startswith(short_issuer)):
        return name_clean
    return f"{issuer_clean} {name_clean}"


def _short_chart_label(name: str, limit: int = 24) -> str:
    s = (name or "").strip()
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "…"


def _plate_html(url: str, alt: str) -> str:
    safe_alt = html.escape(alt)
    if url and url.startswith("https://"):
        safe_url = html.escape(url, quote=True)
        return f'<div class="ska-plate-box"><img class="ska-plate-img" src="{safe_url}" alt="{safe_alt}" loading="lazy"></div>'
    return f'<div class="ska-plate-box" aria-label="{safe_alt}"></div>'


def _compute_wallet_caps(
    persona: dict[str, Any],
    all_cards: dict[str, dict[str, Any]],
    all_benefits: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    ref_m = persona.get("reference_month", "2026-11")
    prev_m = engine.prev_month_of(ref_m)
    items: list[dict[str, Any]] = []
    for cid in persona["owned_card_ids"]:
        card = all_cards.get(cid)
        if not card:
            continue
        state = engine.calculate_remaining_caps(card, all_benefits.get(cid, []), persona["transactions"], prev_m, ref_m)
        items.append({"card": card, **state})
    return items


def _render_header(
    wallet_items: list[dict[str, Any]],
    is_demo_fallback: bool,
) -> None:
    mode_html = '<span class="ska-mode-note">오프라인 계산 모드</span>' if is_demo_fallback else ""

    strip_parts: list[str] = []
    for it in wallet_items:
        total_cap = max(it["total_cap_krw"], 1)
        pct = min(100, int(round(it["used_capped_krw"] / total_cap * 100)))
        dot_cls = "ska-cap-dot--warn" if pct >= 75 else "ska-cap-dot--ok"
        safe_name = html.escape(it["card"]["name"])
        strip_parts.append(
            f'<span class="ska-wallet-item">'
            f'<span class="ska-cap-dot {dot_cls}" aria-hidden="true"></span>'
            f'{safe_name} <span>한도 <span class="ska-num">{pct}%</span></span>'
            f"</span>"
        )

    svg = (
        '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="5" width="20" height="14" rx="2"></rect>'
        '<line x1="2" y1="10" x2="22" y2="10"></line>'
        '<line x1="6" y1="15" x2="10" y2="15"></line>'
        "</svg>"
    )
    header_html = (
        '<header class="ska-header">'
        '<div class="ska-header-top">'
        '<div class="ska-brand">'
        f'<span class="ska-brand-icon" aria-hidden="true">{svg}</span>'
        '<div class="ska-wordmark">smart-card-advisor</div>'
        "</div>"
        f"{mode_html}"
        "</div>"
        f'<div class="ska-wallet-strip">{"".join(strip_parts)}</div>'
        "</header>"
    )
    st.markdown(header_html, unsafe_allow_html=True)


@st.cache_data
def get_data() -> tuple[dict[str, Any], dict, dict, dict, dict]:
    catalog_cards, catalog_benefits = engine.load_catalog()
    persona = engine.load_persona("A")
    all_cards, all_benefits = engine.with_persona_cards(catalog_cards, catalog_benefits, persona)
    return persona, catalog_cards, catalog_benefits, all_cards, all_benefits


def _get_session_bot(api_key: str, model_name: str) -> chatbot.SmartCardChatbot:
    sig = (api_key, model_name)
    if st.session_state.get("_bot_sig") != sig or "_bot" not in st.session_state:
        st.session_state._bot = chatbot.SmartCardChatbot(api_key=api_key, model_name=model_name)
        st.session_state._bot_sig = sig
    return st.session_state._bot


def _render_html_table(headers: list[tuple[str, str]], rows: list[list[tuple[str, str]]]) -> None:
    """웜 페이퍼 원장 스타일 HTML 테이블을 들여쓰기 없이 렌더링합니다."""
    th_html = "".join(f'<th class="{cls}">{html.escape(label)}</th>' for label, cls in headers)
    tr_list = []
    for row in rows:
        tds = "".join(f'<td class="{cls}">{cell_html}</td>' for cell_html, cls in row)
        tr_list.append(f"<tr>{tds}</tr>")
    table_html = (
        '<div class="ska-table-wrap"><table class="ska-table">'
        f"<thead><tr>{th_html}</tr></thead>"
        f'<tbody>{"".join(tr_list)}</tbody>'
        "</table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _render_payment_payload(payload: dict[str, Any]) -> None:
    best = payload.get("best_discount_card")
    if best:
        safe_name = html.escape(best["card_name"])
        safe_benefit = html.escape(str(best.get("matched_benefit_title", "")))
        safe_perf = html.escape(str(best.get("prev_perf_status", "")))
        rem_cap = best.get("remaining_benefit_cap_krw", 0)
        est_note = " (추정)" if best.get("cap_is_estimated") else ""
        plate = _plate_html(best.get("image_url", ""), best["card_name"])
        block_html = (
            '<div class="ska-card-row">'
            f"{plate}"
            "<div>"
            '<div class="ska-rec-kicker">추천 결제 카드</div>'
            f'<div class="ska-rec-card">{safe_name}</div>'
            f'<div class="ska-rec-figure"><span class="ska-num">{best["expected_discount_krw"]:,}</span><span class="ska-rec-unit">원</span></div>'
            '<div class="ska-rec-meta">'
            f'<span>실효율 <strong class="ska-num">{best["effective_rate_pct"]:.2f}%</strong></span>'
            f"<span>적용 혜택 <strong>{safe_benefit}</strong></span>"
            f'<span>결제 후 잔여 <strong class="ska-num">{rem_cap:,}</strong>원{est_note}</span>'
            f"<span>전월실적 <strong>{safe_perf}</strong></span>"
            "</div>"
            "</div>"
            "</div>"
            '<hr class="ska-divider">'
        )
        st.markdown(block_html, unsafe_allow_html=True)

    rows = payload.get("comparisons", [])
    if rows:
        headers = [
            ("카드명", ""),
            ("예상 할인", "num"),
            ("실효율", "num"),
            ("적용 혜택", ""),
            ("결제 후 잔여한도", "num"),
            ("전월실적", ""),
        ]
        body_rows = []
        for idx, r in enumerate(rows):
            est = " (추정)" if r["cap_is_estimated"] else ""
            disc_cls = "num accent" if idx == 0 and r["expected_discount_krw"] > 0 else "num"
            body_rows.append([
                (html.escape(r["card_name"]), ""),
                (f'<span class="ska-num">{r["expected_discount_krw"]:,}</span>원', disc_cls),
                (f'<span class="ska-num">{r["effective_rate_pct"]:.2f}%</span>', "num"),
                (html.escape(r["matched_benefit_title"]), "muted"),
                (f'<span class="ska-num">{r["remaining_benefit_cap_krw"]:,}</span>원{est}', "num"),
                (html.escape(r["prev_perf_status"]), "muted"),
            ])
        _render_html_table(headers, body_rows)


def _render_performance_payload(payload: dict[str, Any]) -> None:
    items = payload.get("items", [])
    parts: list[str] = []
    for idx, item in enumerate(items):
        if idx > 0:
            parts.append('<hr class="ska-divider">')
        card = item["card"]
        prev_p = item["prev_perf"]
        curr_p = item["curr_perf"]
        title = _display_card_title(card.get("issuer", ""), card.get("name", ""))
        safe_title = html.escape(title)
        card_type_kr = CARD_TYPE_LABELS.get(str(card.get("type", "")), str(card.get("type", "")))
        met_text = "전월실적 충족" if prev_p["is_min_met"] else f"실적 {prev_p['remaining_to_min_krw']:,}원 부족"
        total_cap = max(item["total_cap_krw"], 1)
        used_cap = item["used_capped_krw"]
        pct = min(100, int(round(used_cap / total_cap * 100)))
        tone = "warn" if pct >= 75 else "ok"

        callout_html = ""
        if prev_p["benefited_tx_excluded_krw"] > 0:
            callout_html = (
                '<div class="ska-callout ska-callout--warn">'
                f'혜택받은 거래 실적 제외 함정 감지 · <span class="ska-num">{prev_p["benefited_tx_excluded_krw"]:,}</span>원 차감 '
                f'(총 제외 <span class="ska-num">{prev_p["total_excluded_krw"]:,}</span>원)'
                "</div>"
            )
        elif prev_p["total_excluded_krw"] > 0:
            excl_keys = html.escape(", ".join(prev_p["excluded_breakdown"].keys()))
            callout_html = (
                '<div class="ska-callout ska-callout--info">'
                f'약관 실적 제외({excl_keys}) · <span class="ska-num">{prev_p["total_excluded_krw"]:,}</span>원'
                "</div>"
            )

        plate = _plate_html(card.get("image_url", ""), title)
        parts.append(
            '<div class="ska-card-row">'
            f"{plate}"
            "<div>"
            '<div class="ska-ledger-head">'
            f'<span class="ska-ledger-title">{safe_title}</span>'
            f'<span class="ska-ledger-meta">{html.escape(card_type_kr)} · {html.escape(met_text)}</span>'
            "</div>"
            '<div class="ska-gauge-row">'
            f'<span class="ska-gauge-val"><span class="ska-num">{used_cap:,}</span> / <span class="ska-num">{item["total_cap_krw"]:,}</span>원</span>'
            f'<span class="ska-gauge-pct--{tone}"><span class="ska-num">{pct}%</span> 사용 · 잔여 <span class="ska-num">{item["remaining_total_cap_krw"]:,}</span>원</span>'
            "</div>"
            '<div class="ska-gauge-track">'
            f'<div class="ska-gauge-fill ska-gauge-fill--{tone}" style="width:{pct}%;"></div>'
            "</div>"
            '<div class="ska-perf-line">'
            f'전월(<span class="ska-num">{html.escape(prev_p["target_month"])}</span>) 인정 '
            f'<strong class="ska-num">{prev_p["recognized_perf_krw"]:,}</strong>원 / '
            f'필요 <span class="ska-num">{prev_p["required_min_krw"]:,}</span>원 · '
            f'당월 인정 <span class="ska-num">{curr_p["recognized_perf_krw"]:,}</span>원'
            "</div>"
            f"{callout_html}"
            "</div>"
            "</div>"
        )
    if parts:
        st.markdown("".join(parts), unsafe_allow_html=True)

    recent = payload.get("recent_transactions", [])
    if recent:
        with st.expander(f"최근 카드 결제 내역 ({len(recent)}건)"):
            headers = [
                ("일자", ""),
                ("가맹점", ""),
                ("카테고리", ""),
                ("금액", "num"),
            ]
            tx_rows = [
                [
                    (f'<span class="ska-num">{html.escape(str(t["approved_date"]))}</span>', "muted"),
                    (html.escape(str(t["merchant_name"])), ""),
                    (html.escape(str(t["category"])), "muted"),
                    (f'<span class="ska-num">{int(t["amount_krw"]):,}</span>원', "num"),
                ]
                for t in recent
            ]
            _render_html_table(headers, tx_rows)


def _render_top5_chart(top10: list[dict[str, Any]]) -> None:
    top5 = list(reversed(top10[:5]))
    y_pos = list(range(len(top5)))
    labels = [_short_chart_label(r["name"], limit=24) for r in top5]
    values = [r["annual_net_benefit_krw"] for r in top5]
    bar_colors = [
        ACCENT_FOREST if idx == len(top5) - 1 else CHART_BAR_MUTED
        for idx in range(len(top5))
    ]

    fig, ax = plt.subplots(figsize=(6.8, 3.3), dpi=160)
    fig.patch.set_facecolor(PAPER_CARD)
    ax.set_facecolor(PAPER_CARD)

    bars = ax.barh(y_pos, values, color=bar_colors, height=0.52, edgecolor="none")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(CHART_GRID)
    ax.spines["bottom"].set_color(CHART_GRID)
    ax.xaxis.grid(True, linestyle="--", linewidth=0.7, color=CHART_GRID, alpha=0.85)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: "0" if x == 0 else f"{int(round(x / 10000))}만"))
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", colors=INK_MUTED, labelsize=8.5)
    ax.tick_params(axis="y", colors=INK_PRIMARY, labelsize=9.2, length=0)
    ax.set_xlabel("연간 순혜택 (원)", color=INK_SECONDARY, fontsize=8.8, labelpad=8)
    ax.set_title(
        "원카드 TOP 5 연간 순혜택 비교",
        color=INK_PRIMARY,
        fontsize=10.5,
        fontweight="normal",
        loc="left",
        pad=12,
    )

    max_val = max(values) if values else 0
    if max_val > 0:
        ax.set_xlim(0, max_val * 1.28)
    for idx, (bar, val) in enumerate(zip(bars, values)):
        is_top = idx == len(values) - 1
        ax.text(
            bar.get_width() + max(max_val * 0.02, 500),
            bar.get_y() + bar.get_height() / 2,
            f"{val:,}원",
            va="center",
            ha="left",
            fontsize=8.5,
            fontweight="normal",
            color=ACCENT_FOREST if is_top else INK_SECONDARY,
        )

    fig.tight_layout()
    st.pyplot(fig, width="stretch")
    plt.close(fig)


def _render_category_rank_list(cat_spend: dict[str, int]) -> None:
    if not cat_spend:
        return
    items = list(cat_spend.items())[:8]
    max_amt = max(v for _, v in items) or 1
    rows_html = []
    for idx, (cat, amt) in enumerate(items):
        width_pct = max(4, int(round(amt / max_amt * 100)))
        bar_cls = "ska-rank-bar ska-rank-bar--top" if idx == 0 else "ska-rank-bar"
        rows_html.append(
            '<div class="ska-rank-row">'
            f'<span class="ska-rank-name">{html.escape(str(cat))}</span>'
            f'<div class="ska-rank-bar-wrap"><div class="{bar_cls}" style="width:{width_pct}%;"></div></div>'
            f'<span class="ska-rank-amt"><span class="ska-num">{amt:,}</span>원</span>'
            "</div>"
        )
    st.markdown(
        '<div class="ska-section-label">카테고리별 월 평균 지출</div>'
        f'<div class="ska-rank-list">{"".join(rows_html)}</div>',
        unsafe_allow_html=True,
    )


def _render_history_payload(payload: dict[str, Any]) -> None:
    baseline = payload["baseline"]
    top10 = payload["single_top"]
    synergy = payload["two_top"]
    cat_spend = payload["category_monthly"]

    base_net = baseline["annual_net_benefit_krw"]

    # 1) 한눈에 보는 최적 추천 결론 카드 (기존 .ska-card-row 디자인 재사용)
    if top10:
        s1 = top10[0]
        s1_net = s1["annual_net_benefit_krw"]
        s1_title = _display_card_title(s1.get("issuer", ""), s1.get("name", ""))
        use_two = bool(synergy and synergy[0]["annual_net_benefit_krw"] > s1_net)
        if use_two:
            t1 = synergy[0]
            t1_net = t1["annual_net_benefit_krw"]
            gain = t1_net - base_net
            monthly_gain = round(gain / 12)
            new_title = _display_card_title(t1.get("new_card_issuer", ""), t1.get("new_card_name", ""))
            hero_name = f"{t1['keep_card_name']} + {new_title}"
            plate = _plate_html(t1.get("new_card_image_url", ""), new_title)
            fig_html = (
                f'연 <span class="ska-num">{gain:+,}</span><span class="ska-rec-unit">원 이득</span>'
                if gain > 0
                else f'연 <span class="ska-num">{t1_net:,}</span><span class="ska-rec-unit">원</span>'
            )
            meta_html = (
                f'<span>현재 연 <strong class="ska-num">{base_net:,}</strong>원 → 합산 연 <strong class="ska-num">{t1_net:,}</strong>원</span>'
                f'<span>월 <strong class="ska-num">{monthly_gain:+,}</strong>원 추가</span>'
                f'<span>원카드 1위 대비 <strong class="ska-num">{t1["gain_vs_best_single_krw"]:+,}</strong>원</span>'
            )
            kicker = "최적 추천 · 투카드 조합"
        else:
            gain = s1_net - base_net
            monthly_gain = round(gain / 12)
            hero_name = s1_title
            plate = _plate_html(s1.get("image_url", ""), s1_title)
            fig_html = (
                f'연 <span class="ska-num">{gain:+,}</span><span class="ska-rec-unit">원 이득</span>'
                if gain > 0
                else f'연 <span class="ska-num">{s1_net:,}</span><span class="ska-rec-unit">원</span>'
            )
            meta_html = (
                f'<span>현재 연 <strong class="ska-num">{base_net:,}</strong>원 → 추천 연 <strong class="ska-num">{s1_net:,}</strong>원</span>'
                f'<span>월 <strong class="ska-num">{monthly_gain:+,}</strong>원 추가</span>'
                f'<span>연회비 <strong class="ska-num">{s1["annual_fee_domestic"]:,}</strong>원 차감</span>'
                f'<span>피킹률 <strong class="ska-num">{s1["picking_rate_pct"]:.2f}%</strong></span>'
            )
            kicker = "최적 추천 · 원카드 전환"

        st.markdown(
            '<div class="ska-card-row">'
            f"{plate}"
            "<div>"
            f'<div class="ska-rec-kicker">{kicker}</div>'
            f'<div class="ska-rec-card">{html.escape(hero_name)}</div>'
            f'<div class="ska-rec-figure">{fig_html}</div>'
            f'<div class="ska-rec-meta">{meta_html}</div>'
            "</div>"
            "</div>"
            '<hr class="ska-divider">',
            unsafe_allow_html=True,
        )

    # 2) 현재 vs 원카드 1위 vs 투카드 1위 핵심 3열 비교
    stat_cards = [
        '<div class="ska-stat-card">'
        '<div class="ska-stat-label">현재 보유 (유지 시)</div>'
        f'<div class="ska-stat-value"><span class="ska-num">{base_net:,}</span>원</div>'
        '<div class="ska-stat-delta">보유 2장 합산 연 순혜택</div>'
        "</div>"
    ]
    if top10:
        s1_net = top10[0]["annual_net_benefit_krw"]
        diff_base = s1_net - base_net
        d_cls = "ska-stat-delta ska-stat-delta--pos" if diff_base > 0 else "ska-stat-delta"
        stat_cards.append(
            '<div class="ska-stat-card">'
            f'<div class="ska-stat-label">원카드 1위 · {html.escape(top10[0]["name"])}</div>'
            f'<div class="ska-stat-value ska-stat-value--accent"><span class="ska-num">{s1_net:,}</span>원</div>'
            f'<div class="{d_cls}">현재 대비 <span class="ska-num">{diff_base:+,}</span>원 · <span style="white-space:nowrap;">피킹률 <span class="ska-num">{top10[0]["picking_rate_pct"]:.2f}%</span></span></div>'
            "</div>"
        )
    if synergy:
        t1_net = synergy[0]["annual_net_benefit_krw"]
        diff_base_t = t1_net - base_net
        diff_s1 = synergy[0]["gain_vs_best_single_krw"]
        d_cls = "ska-stat-delta ska-stat-delta--pos" if diff_s1 > 0 else "ska-stat-delta"
        stat_cards.append(
            '<div class="ska-stat-card">'
            f'<div class="ska-stat-label">투카드 1위 · +{html.escape(synergy[0]["new_card_name"])}</div>'
            f'<div class="ska-stat-value"><span class="ska-num">{t1_net:,}</span>원</div>'
            f'<div class="{d_cls}">현재 대비 <span class="ska-num">{diff_base_t:+,}</span>원 (원카드 대비 <span class="ska-num">{diff_s1:+,}</span>원)</div>'
            "</div>"
        )
    st.markdown(f'<div class="ska-stat-grid">{"".join(stat_cards)}</div>', unsafe_allow_html=True)

    if top10:
        _render_top5_chart(top10)

    # 3) 상세 표와 카테고리 지출은 접어서 첫 화면 복잡도 제거
    with st.expander("상세 비교표 보기 (원카드 TOP 10 · 투카드 시너지 · 소비 내역)", expanded=False):
        _render_category_rank_list(cat_spend)

        if top10:
            top3_items = []
            for idx, card in enumerate(top10[:3]):
                title = _display_card_title(card.get("issuer", ""), card.get("name", ""))
                top3_items.append(
                    '<div class="ska-top3-item">'
                    f'{_plate_html(card.get("image_url", ""), title)}'
                    f'<div class="ska-top3-rank"><span class="ska-num">{idx + 1}</span>위</div>'
                    f'<div class="ska-top3-name">{html.escape(title)}</div>'
                    "</div>"
                )
            st.markdown(
                '<hr class="ska-divider">'
                '<div class="ska-section-label">원카드 TOP 10 (연회비 차감 연간 순혜택)</div>'
                f'<div class="ska-top3-grid">{"".join(top3_items)}</div>',
                unsafe_allow_html=True,
            )
            headers = [
                ("순위", "center"),
                ("카드명", ""),
                ("유형", "center"),
                ("월 혜택", "num"),
                ("연회비", "num"),
                ("연 순혜택", "num"),
                ("피킹률", "num"),
            ]
            top_rows = []
            for i, r in enumerate(top10, 1):
                label = _display_card_title(r["issuer"], r["name"])
                type_kr = CARD_TYPE_LABELS.get(str(r["type"]), str(r["type"]))
                net_cls = "num accent" if i == 1 else "num"
                top_rows.append([
                    (f'<span class="ska-num">{i}</span>', "center muted"),
                    (html.escape(label), ""),
                    (html.escape(type_kr), "center muted"),
                    (f'<span class="ska-num">{r["monthly_benefit_krw"]:,}</span>원', "num"),
                    (f'<span class="ska-num">{r["annual_fee_domestic"]:,}</span>원', "num muted"),
                    (f'<span class="ska-num">{r["annual_net_benefit_krw"]:,}</span>원', net_cls),
                    (f'<span class="ska-num">{r["picking_rate_pct"]:.2f}%</span>', "num"),
                ])
            _render_html_table(headers, top_rows)

        if synergy:
            st.markdown('<div class="ska-section-label">투카드 시너지 TOP 3 (기존 유지 + 신규 1장)</div>', unsafe_allow_html=True)
            headers = [
                ("유지 카드", ""),
                ("신규 추천 카드", ""),
                ("월 배분(유지/신규)", "num"),
                ("합산 연 순혜택", "num"),
                ("원카드 대비", "num"),
            ]
            syn_rows = []
            for s in synergy[:3]:
                new_label = _display_card_title(s["new_card_issuer"], s["new_card_name"])
                diff = s["gain_vs_best_single_krw"]
                diff_cls = "num accent" if diff > 0 else "num muted"
                syn_rows.append([
                    (html.escape(s["keep_card_name"]), ""),
                    (html.escape(new_label), ""),
                    (f'<span class="ska-num">{s["keep_monthly_spend_krw"]:,} / {s["new_monthly_spend_krw"]:,}</span>원', "num muted"),
                    (f'<span class="ska-num">{s["annual_net_benefit_krw"]:,}</span>원', "num"),
                    (f'<span class="ska-num">{diff:+,}</span>원', diff_cls),
                ])
            _render_html_table(headers, syn_rows)


def _render_payload(kind: str | None, payload: dict[str, Any] | None) -> None:
    if not kind or not payload:
        return
    if kind == "payment":
        _render_payment_payload(payload)
    elif kind == "performance":
        _render_performance_payload(payload)
    elif kind == "history":
        _render_history_payload(payload)


def _welcome_message(persona: dict[str, Any], cards: dict[str, dict[str, Any]]) -> dict[str, Any]:
    owned_names = [cards[cid]["name"] for cid in persona["owned_card_ids"] if cid in cards]
    owned_label = " · ".join(owned_names) if owned_names else " · ".join(persona["owned_card_ids"])
    return {
        "role": "assistant",
        "content": (
            f"보유 카드({owned_label})와 최근 3개월 결제 내역이 연결되었습니다. "
            "결제 전 보유 카드 비교, 당월 실적·한도 조회, 소비 내역 기반 카드 추천을 바로 계산할 수 있습니다."
        ),
        "kind": None,
        "payload": None,
    }


def _extract_pending_amount_krw(text: str) -> int:
    """보류 중인 결제의 금액 응답에서 원화 금액을 추출합니다(단위 없는 숫자 포함)."""
    amt = chatbot.extract_amount_krw(text)
    if amt > 0:
        return amt
    cleaned = re.sub(r"[\s,₩]", "", (text or "").strip())
    if re.fullmatch(r"\d+", cleaned):
        val = int(cleaned)
        if 100 <= val <= 50_000_000:
            return val
    return 0


def _build_performance_bundle(persona: dict[str, Any], cards: dict, benefits_map: dict) -> tuple[str, dict[str, Any]]:
    items = _compute_wallet_caps(persona, cards, benefits_map)
    ctx = chatbot.format_performance_context("내", items)
    recent = sorted(persona["transactions"], key=lambda x: x["approved_date"], reverse=True)[:15]
    return ctx, {"items": items, "recent_transactions": recent}


def _build_history_bundle(
    persona: dict[str, Any],
    catalog_cards: dict,
    catalog_benefits: dict,
    all_cards: dict,
    all_benefits: dict,
) -> tuple[str, dict[str, Any]]:
    txs = persona["transactions"]
    baseline = engine.evaluate_current_portfolio(persona["owned_card_ids"], all_cards, all_benefits, txs)
    top10 = engine.evaluate_single_cards(catalog_cards, catalog_benefits, txs, top_n=10)
    best_net = top10[0]["annual_net_benefit_krw"] if top10 else 0
    two_top = engine.evaluate_two_card_synergy(
        persona["owned_card_ids"], all_cards, all_benefits, txs, top_n=3, best_single_net=best_net
    )
    df = pd.DataFrame(txs)
    months = max(1, df["approved_date"].str.slice(0, 7).nunique()) if not df.empty else 1
    cat_monthly = (
        (df.groupby("category")["amount_krw"].sum() / months).round().astype(int).sort_values(ascending=False).to_dict()
        if not df.empty
        else {}
    )
    ctx = chatbot.format_history_context("내", baseline, top10, two_top)
    return ctx, {"baseline": baseline, "single_top": top10, "two_top": two_top, "category_monthly": cat_monthly}


def _compact_offline_summary(kind: str, payload: dict[str, Any]) -> str:
    """오프라인 폴백 시 이미 렌더된 시각 페이로드와 중복되는 마크다운 표 대신 1줄 요약을 반환합니다."""
    if kind == "payment":
        best = payload.get("best_discount_card")
        if best:
            return f"**{best['card_name']}** 결제 시 예상 할인 **{best['expected_discount_krw']:,}원**({best['effective_rate_pct']:.2f}%)이 가장 유리합니다."
        return "보유 카드별 예상 할인 비교 결과입니다."
    if kind == "performance":
        return "보유 카드별 당월 할인한도 사용률과 전월 인정실적 현황입니다."
    if kind == "history":
        top = payload.get("single_top") or []
        base_net = (payload.get("baseline") or {}).get("annual_net_benefit_krw", 0)
        if top:
            s1 = top[0]
            gain = s1["annual_net_benefit_krw"] - base_net
            title = _display_card_title(s1.get("issuer", ""), s1.get("name", ""))
            return (
                f"현재 보유 카드(연 **{base_net:,}원**) 대신 **{title}** 1장으로 바꾸면 "
                f"연 **{s1['annual_net_benefit_krw']:,}원**으로 현재보다 **연 {gain:+,}원** 더 이득입니다."
            )
        return "최근 3개월 결제 내역 기반 카드 추천 결과입니다."
    return ""


def _handle_turn(
    user_text: str,
    uploaded_file: Any,
    bot: chatbot.SmartCardChatbot,
    persona: dict[str, Any],
    catalog_cards: dict,
    catalog_benefits: dict,
    all_cards: dict,
    all_benefits: dict,
) -> tuple[str, str | None, dict[str, Any] | None]:
    ref_m = persona.get("reference_month", "2026-11")

    # 1) 온라인 결제화면 캡처 이미지 첨부 처리
    if uploaded_file is not None:
        st.session_state.pop("pending_payment", None)
        try:
            if hasattr(uploaded_file, "seek"):
                uploaded_file.seek(0)
            pil_img = Image.open(uploaded_file)
        except Exception:
            return (
                "첨부된 이미지를 읽지 못했습니다. PNG·JPG·WEBP 형식의 올바른 결제 화면 캡처를 다시 첨부해 주세요.",
                "direct",
                None,
            )
        parsed = chatbot.parse_online_checkout_image(
            pil_img,
            client=bot.client,
            model_name=bot.model_name,
            filename=getattr(uploaded_file, "name", ""),
        )
        amt = parsed.get("amount_krw", 0) or chatbot.extract_amount_krw(user_text)
        if amt <= 0:
            st.session_state.pending_payment = {
                "merchant_name": parsed["merchant_name"],
                "category": parsed["category"],
                "channel": "online",
                "url": "",
            }
            msg = (
                f"{parsed['message']}\n\n"
                f"**{parsed['merchant_name']}**(`{parsed['category']}` · 온라인) 결제 화면으로 확인했으나 "
                "결제 금액을 자동으로 읽지 못했습니다. 결제 예정 금액을 입력해 주시면 보유 카드별 할인액을 계산합니다."
            )
            return msg, "direct", None
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"],
            all_cards,
            all_benefits,
            persona["transactions"],
            merchant_name=parsed["merchant_name"],
            category=parsed["category"],
            channel="online",
            amount_krw=amt,
            reference_month=ref_m,
        )
        ctx = f"{parsed['message']}\n\n" + chatbot.format_payment_context(res)
        return ctx, "payment", res

    # 2) 대화 초기화 명령
    if user_text.strip() in {"초기화", "대화 초기화", "리셋"}:
        bot.reset()
        st.session_state.pop("pending_payment", None)
        st.session_state.messages = [_welcome_message(persona, all_cards)]
        st.rerun()

    intent = chatbot.parse_chat_intent(user_text)
    kind = intent["intent"]

    # 3) 직전 턴에서 금액 입력 대기 중인 결제 처리
    pending = st.session_state.get("pending_payment")
    if pending:
        pending_amt = _extract_pending_amount_krw(user_text)
        is_new_intent = kind in {"payment_url", "history_recommend", "performance_check"}
        is_new_merchant = kind == "payment_query" and intent.get("category", "기타") != "기타"
        if pending_amt > 0 and not is_new_intent and not is_new_merchant:
            st.session_state.pop("pending_payment", None)
            res = engine.recommend_owned_cards_for_payment(
                persona["owned_card_ids"],
                all_cards,
                all_benefits,
                persona["transactions"],
                merchant_name=pending["merchant_name"],
                category=pending["category"],
                channel=pending["channel"],
                amount_krw=pending_amt,
                reference_month=ref_m,
            )
            return chatbot.format_payment_context(res), "payment", res
        if is_new_intent or is_new_merchant:
            st.session_state.pop("pending_payment", None)

    # 4) 결제 내역 분석 & 카드 추천
    if kind == "history_recommend":
        ctx, payload = _build_history_bundle(persona, catalog_cards, catalog_benefits, all_cards, all_benefits)
        return ctx, "history", payload

    # 5) 보유 카드 실적 · 할인한도 · 마이데이터 현황
    if kind == "performance_check":
        ctx, payload = _build_performance_bundle(persona, all_cards, all_benefits)
        return ctx, "performance", payload

    # 6) 온라인 URL 결제 전 보유 카드 추천
    if kind == "payment_url":
        try:
            parsed = chatbot.parse_online_url(
                intent["url"],
                client=bot.client,
                model_name=bot.model_name,
                fetch_price=(intent["amount_krw"] == 0),
            )
        except ValueError as exc:
            return str(exc), "direct", None
        amt = intent["amount_krw"] or parsed.get("price_krw", 0)
        if amt <= 0:
            st.session_state.pending_payment = {
                "merchant_name": parsed["merchant_name"],
                "category": parsed["category"],
                "channel": "online",
                "url": parsed["url"],
            }
            if parsed.get("price_status") == "blocked":
                reason = "해당 사이트의 보안 정책이나 동적 로딩으로 인해 상품 가격을 자동으로 불러오지 못했습니다."
            else:
                reason = "해당 페이지에서 상품 가격 정보를 자동으로 확인하지 못했습니다(동적 로딩 또는 가격 미표기)."
            msg = (
                f"**{parsed['merchant_name']}**(`{parsed['category']}` · 온라인) 링크를 확인했습니다.\n\n"
                f"{reason} 결제 예정 금액을 입력해 주시면 보유 카드별 할인액을 바로 계산합니다."
            )
            return msg, "direct", None
        price_note = (
            f"\n상품 페이지 확인 금액 {amt:,}원 기준"
            if intent["amount_krw"] == 0 and parsed.get("price_krw", 0) > 0
            else ""
        )
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"],
            all_cards,
            all_benefits,
            persona["transactions"],
            merchant_name=parsed["merchant_name"],
            category=parsed["category"],
            channel="online",
            amount_krw=amt,
            reference_month=ref_m,
        )
        return chatbot.format_payment_context(res) + price_note, "payment", res

    # 7) 오프라인/상호/업종 결제 전 보유 카드 추천
    if kind == "payment_query":
        off = chatbot.parse_offline_input(category=intent["category"], merchant_name=intent["merchant_name"])
        if off["needs_clarification"]:
            return off["clarification_message"], "direct", None
        amt = intent["amount_krw"]
        if amt <= 0:
            st.session_state.pending_payment = {
                "merchant_name": off["merchant_name"],
                "category": off["category"],
                "channel": intent["channel"],
                "url": "",
            }
            channel_label = "온라인" if intent["channel"] == "online" else "오프라인"
            target_label = off["merchant_name"] or off["category"]
            msg = (
                f"**{target_label}**(`{off['category']}` · {channel_label}) 결제 기준으로 확인했습니다.\n\n"
                "결제 예정 금액을 입력해 주시면 보유 카드별 할인액을 계산합니다."
            )
            return msg, "direct", None
        res = engine.recommend_owned_cards_for_payment(
            persona["owned_card_ids"],
            all_cards,
            all_benefits,
            persona["transactions"],
            merchant_name=off["merchant_name"],
            category=off["category"],
            channel=intent["channel"],
            amount_krw=amt,
            reference_month=ref_m,
        )
        return chatbot.format_payment_context(res), "payment", res

    # 8) 일반 질문 및 후속 질의 — 이전 대화 맥락 유지를 위해 실적 표를 덮어쓰지 않음
    return "", None, None


def main() -> None:
    st.set_page_config(
        page_title="smart-card-advisor",
        page_icon=None,
        layout="centered",
        initial_sidebar_state="collapsed",
    )
    _load_dotenv()
    _configure_korean_font()
    _inject_theme()

    persona, catalog_cards, catalog_benefits, all_cards, all_benefits = get_data()
    api_key = chatbot._resolve_api_key()
    bot = _get_session_bot(api_key, chatbot.DEFAULT_MODEL)
    if "messages" not in st.session_state:
        st.session_state.messages = [_welcome_message(persona, all_cards)]

    wallet_items = _compute_wallet_caps(persona, all_cards, all_benefits)
    _render_header(wallet_items, bot.is_demo_fallback)

    for msg in st.session_state.messages:
        avatar = ASSISTANT_AVATAR if msg["role"] == "assistant" else USER_AVATAR
        with st.chat_message(msg["role"], avatar=avatar):
            _render_payload(msg.get("kind"), msg.get("payload"))
            if msg["content"]:
                st.markdown(msg["content"])

    prompt = st.chat_input(
        "질문을 입력하세요",
        accept_file=True,
        file_type=["png", "jpg", "jpeg", "webp"],
    )
    if not prompt:
        return

    user_text = (prompt.text or "").strip() if hasattr(prompt, "text") else str(prompt).strip()
    files = list(prompt.files) if hasattr(prompt, "files") and prompt.files else []
    uploaded = files[0] if files else None
    display_user = user_text or (f"[결제화면 캡처 첨부: {uploaded.name}]" if uploaded else "")

    st.session_state.messages.append({"role": "user", "content": display_user, "kind": None, "payload": None})
    with st.chat_message("user", avatar=USER_AVATAR):
        if uploaded is not None:
            st.image(uploaded, width=220)
        if user_text:
            st.markdown(user_text)

    ctx, kind, payload = _handle_turn(
        user_text, uploaded, bot, persona, catalog_cards, catalog_benefits, all_cards, all_benefits
    )

    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        _render_payload(kind, payload)
        if kind == "direct":
            reply_text = ctx
            st.markdown(reply_text)
            bot.record_turn(display_user, reply_text)
        elif payload and bot.is_demo_fallback:
            # 페이로드에 이미 카드/표/차트를 렌더링했으므로 오프라인 폴백 시 중복 마크다운 표 대신 간결 요약만 표시
            reply_text = _compact_offline_summary(kind or "", payload)
            st.markdown(reply_text)
            bot.record_turn(chatbot.SmartCardChatbot._build_prompt(display_user, ctx), reply_text)
        else:
            gen = bot.reply_stream(display_user, engine_context=ctx)
            first_chunk = next(gen, "")
            if payload and first_chunk.startswith("> **[데모 폴백 모드]**"):
                # 일시 오류로 폴백 전환된 경우에도 이미 렌더된 페이로드와 중복되는 표를 숨김
                reply_text = _compact_offline_summary(kind or "", payload)
                st.markdown(reply_text)
            else:
                def _rest_stream():
                    if first_chunk:
                        yield first_chunk
                    yield from gen

                reply_text = str(st.write_stream(_rest_stream()) or "")

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": reply_text,
            "kind": None if kind == "direct" else kind,
            "payload": payload,
        }
    )


if __name__ == "__main__":
    main()
