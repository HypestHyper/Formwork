"""The app stylesheet, generated from the palette. Palette tokens look like {PRIMARY}."""

from __future__ import annotations

import re

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from . import motion, theme  # noqa: E402

FONT = '"Google Sans Flex", "Google Sans", "Noto Sans", sans-serif'
ICON = '"Material Symbols Rounded"'

CSS = """
window, dialog, window.background { font-family: {FONT}; font-size: 14px; color: {ON_SURFACE}; }
/* (not on dialog: an Adw.Dialog's node covers the whole window, and painting it hid the window behind) */
window, window.background, dialog sheet { background: {SURFACE_CONTAINER_LOW}; }
dialog.background, window.dialog { background: {SURFACE_CONTAINER}; }
/* Compact bars: the document gets the room. 44px header with 6px around it leaves 32px for buttons, so they stay round. */
headerbar { background: transparent; box-shadow: none; border: none; min-height: 44px; padding: 0 6px; color: {ON_SURFACE}; }
headerbar > windowhandle > box { padding: 6px 0; }
toolbarview > .top-bar, toolbarview > .bottom-bar { background: transparent; box-shadow: none; }
windowtitle .title { font-size: 13px; font-weight: 700; padding: 0; margin: 0; }
windowtitle .subtitle { font-size: 11px; padding: 0; margin: 0; }
windowcontrols { margin: 0; }
windowcontrols button { min-width: 28px; min-height: 26px; padding: 0; border-radius: 14px; margin: 3px 1px; }
windowcontrols button image { padding: 0; background: none; }

/* Type scale */
.app-title { font-size: 16px; font-weight: 700; }
.display { font-size: 28px; font-weight: 700; }
.title { font-size: 22px; font-weight: 700; }
row .title { font-size: inherit; font-weight: inherit; }  /* list row names stay body text */
.heading { font-size: 16px; font-weight: 700; }
.body { font-size: 14px; }
.small { font-size: 14px; }
.tiny { font-size: 12px; }
.dim { color: {ON_SURFACE_VARIANT}; }
.faint { color: {OUTLINE}; }
.accent { color: {PRIMARY_TEXT}; }
.error-text { color: {ERROR}; }
.tnum { font-feature-settings: "tnum"; }

.icon { font-family: {ICON}; font-size: 20px; font-weight: 400;
  font-variation-settings: "FILL" 0, "wght" 400, "opsz" 24; min-width: 20px; }
.icon.filled { font-variation-settings: "FILL" 1, "wght" 500, "opsz" 24; }
.icon.big { font-size: 64px; min-width: 64px; }
.icon.medium { font-size: 28px; min-width: 28px; }

/* Buttons: pills that square off while pressed */
button { border: none; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; background-image: none; outline: none; border-radius: 6px;
  min-height: 32px; padding: 0 14px; font-weight: 500; font-size: 14px;
  background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE};
  transition: background-color {FX_FAST}, color {FX_FAST}, opacity {FX_DEFAULT}; }
button:hover { background-color: {SURFACE_CONTAINER_HIGH}; }
button:active { background-color: {SURFACE_CONTAINER_HIGHEST}; }
button:focus-visible { box-shadow: 0 0 0 2px {PRIMARY}; }
button:disabled { opacity: .45; }
button.filled { background-color: {PRIMARY}; color: {ON_PRIMARY}; font-weight: 600; box-shadow: none; }
button.filled:hover { background-color: {PRIMARY_HOVER}; }
button.text { background-color: transparent; color: {PRIMARY_TEXT}; box-shadow: none; }
button.text:hover { background-color: alpha({PRIMARY}, .10); }
button.outlined { background-color: transparent; color: {PRIMARY_TEXT}; box-shadow: inset 0 0 0 1px {OUTLINE}; }
button.flat { background-color: transparent; color: {ON_SURFACE_VARIANT}; box-shadow: none; }
button.flat:hover { background-color: alpha({ON_SURFACE}, .08); }
button.danger { background-color: {ERROR_CONTAINER}; color: {ON_ERROR_CONTAINER}; box-shadow: none; }
button.suggested-action { background-color: {PRIMARY}; color: {ON_PRIMARY}; font-weight: 600; box-shadow: none; }
button.suggested-action:hover { background-color: {PRIMARY_HOVER}; }
button.destructive-action { background-color: {ERROR_CONTAINER}; color: {ON_ERROR_CONTAINER}; box-shadow: none; }
button.small { min-height: 28px; padding: 0 10px; font-size: 13px; border-radius: 4px; }
button.circle { min-width: 32px; min-height: 32px; padding: 0; border-radius: 6px; }
button.circle.small { min-width: 28px; min-height: 28px; }
button.circle:checked { background-color: {PRIMARY}; color: {ON_PRIMARY}; }
menubutton > button { min-width: 34px; padding: 0; }

/* A calendar's month and year arrows are small controls, not pill buttons */
calendar { background: transparent; border: none; color: {ON_SURFACE}; padding: 2px; }
calendar > header button, popover calendar > header button { min-width: 26px; min-height: 26px; padding: 0;
  border-radius: 4px; box-shadow: none; background-color: transparent; color: {ON_SURFACE_VARIANT}; }
calendar > header button:hover, popover calendar > header button:hover { background-color: alpha({ON_SURFACE}, .08); }
calendar > header { padding: 2px; border: none; }
calendar > header label { color: {ON_SURFACE}; font-weight: 600; }
calendar > grid > label.day-number { min-width: 28px; min-height: 28px; border-radius: 4px; }
calendar > grid > label.day-number:selected { background-color: {PRIMARY}; color: {ON_PRIMARY}; }

/* Segmented tab bar */
.tabbar { background: {SURFACE_CONTAINER_HIGH}; border-radius: 8px; padding: 3px; }
.tabbar > button { background-color: transparent; color: {ON_SURFACE_VARIANT}; border-radius: 6px; box-shadow: none;
  min-height: 28px; padding: 0 10px; font-weight: 500;
  transition: background-color {FX_FAST}, color {FX_FAST}; }
.tabbar > button:hover { background-color: {SURFACE_CONTAINER_HIGH}; }
.tabbar > button:checked { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; box-shadow: 0 1px 2px {SHADOW_M}; }
.tabbar > button:checked .icon { font-variation-settings: "FILL" 1, "wght" 500, "opsz" 24; }

/* Surfaces */
.pane { background: {SURFACE_CONTAINER_LOW}; border-radius: 0; margin: 0; }
.pane.content { background: {SURFACE_CONTAINER_LOWEST}; margin: 0; border-left: 1px solid {OUTLINE_VARIANT}; }
.card { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 8px; padding: 16px; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }

searchentry, entry, .search { background: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; border-radius: 6px;
  min-height: 32px; padding: 0 10px; border: none; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; outline: none; }
searchentry:focus-within, entry:focus-within { box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}, inset 0 -2px 0 {PRIMARY}; }
searchentry image, entry image { color: {ON_SURFACE_VARIANT}; }

/* Lists */
list.items, list.items > row { background: none; }
list.items > row { border-radius: 6px; padding: 0; margin: 1px 0; transition: background-color {FX_FAST}; }
list.items > row:hover { background-color: alpha({ON_SURFACE}, .06); }
list.items > row:selected { background-color: {SECONDARY_CONTAINER}; color: {ON_SECONDARY_CONTAINER}; }
list.items > row:focus-visible { outline: 2px solid {PRIMARY}; outline-offset: -2px; }
/* Left edges line up: search field, tab bar and list tiles all start at the same x. */
.item-row { padding: 6px 10px 6px 4px; min-height: 40px; }
.item-tile { background: transparent; color: {PRIMARY_TEXT}; border-radius: 6px; min-width: 32px; min-height: 32px; }
.item-tile .icon { color: {PRIMARY_TEXT}; }
list.items > row button.row-action { opacity: 0; transition: opacity {FX_FAST}; }
list.items > row:hover button.row-action, list.items > row:selected button.row-action, button.row-action:focus-visible { opacity: 1; }
.hit { font-size: 12px; color: {ON_SURFACE_VARIANT}; }
.hit-mark { color: {PRIMARY_TEXT}; font-weight: 700; }

/* Empty states */
.empty-icon { background: {PRIMARY_CONTAINER}; color: {ON_PRIMARY_CONTAINER}; border-radius: 48px; min-width: 96px; min-height: 96px; }
.empty-icon .icon { color: {ON_PRIMARY_CONTAINER}; }

/* Accent swatches */
button.swatch { min-width: 32px; min-height: 32px; padding: 0; border-radius: 16px; }
button.swatch:checked { border-radius: 10px; box-shadow: inset 0 0 0 3px {ON_SURFACE}; }
{SWATCHES}

/* Editor */
.block-card { background: {SURFACE_CONTAINER}; border-radius: 8px; padding: 12px 16px 16px 16px; }
entry.doc-title { background: transparent; font-size: 13px; font-weight: 600; box-shadow: none; padding: 0 8px; min-height: 26px; border-radius: 4px; }
.doc-head entry.doc-title { min-height: 0; margin: 0; }
.doc-head windowtitle .subtitle { margin-top: 0; }
.doc-head windowtitle { margin: 0; }  /* Adwaita pulls it up by 6px, onto the name above it */
entry.doc-title:hover { box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
entry.doc-title:focus-within { background: {SURFACE_CONTAINER_LOWEST}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}, inset 0 -2px 0 {PRIMARY}; }
entry.title-entry { font-size: 20px; font-weight: 700; }
textview.textarea { background: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; border-radius: 6px; min-height: 64px; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
textview.textarea text { background: transparent; color: {ON_SURFACE}; }
.tabbar.seg { padding: 2px; border-radius: 6px; background: {SURFACE_CONTAINER_HIGH}; }
.tabbar.seg > button { min-height: 24px; padding: 0 10px; font-size: 13px; border-radius: 4px; }
.rb-document .tabbar.seg > button { min-height: 24px; padding: 0 9px; }
.rb-document .icon { font-size: 16px; min-width: 16px; }
button.date-picker { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; font-weight: 500; border-radius: 6px; }
button.tonal { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; }
.add-bar { padding: 2px 0; }
.add-bar flowboxchild { padding: 0; }
dropdown > button { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; border-radius: 6px; min-height: 32px; }
spinbutton { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 6px; min-height: 28px; border: none; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
spinbutton text { background: transparent; }
spinbutton button { min-height: 26px; min-width: 26px; padding: 0; margin: 1px; border-radius: 4px; background: transparent; box-shadow: none; }

.tpl-panel { background: {SURFACE_CONTAINER_LOW}; border-radius: 8px; margin: 6px 8px 8px 0; }
button.tpl-item { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; border-radius: 6px; font-weight: 500;
  min-height: 30px; padding: 0 10px; }

.paper { background: white; border-radius: 4px; box-shadow: 0 2px 14px {SHADOW_M}; }

button.filter { border-radius: 14px; padding: 0 12px; min-height: 32px; font-weight: 500; font-size: 14px;
  background-color: transparent; color: {ON_SURFACE_VARIANT}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
button.filter:hover { background-color: alpha({ON_SURFACE}, .06); }
button.filter:checked { background-color: {PRIMARY_CONTAINER}; color: {ON_PRIMARY_CONTAINER}; box-shadow: none; }
.block-card { transition: box-shadow {FX_DEFAULT}; }
.block-card.flash { box-shadow: 0 0 0 3px {PRIMARY}; }
textview.scan-text { font-family: monospace; font-size: 13px; }

/* ---- Page view: a sheet of paper on a desk. Paper stays white and black in every theme, like print. ---- */
.pg-desk { background: {SURFACE_CONTAINER_HIGH}; }
.pg-paper { background: #ffffff; color: #000000; border-radius: 0; box-shadow: 0 0 0 1px rgba(0,0,0,.06), 0 2px 6px {SHADOW_M}; }
.pg-paper label { color: #000000; }
.pg-sheet { box-shadow: 0 0 0 1px rgba(0,0,0,.06), 0 2px 6px {SHADOW_M}; }  /* the sheet's own: the paper inside is clipped */
entry.pg-entry, entry.pg-entry:focus-within, entry.pg-entry:hover {
  background: transparent; color: #000000; border: none; box-shadow: none; outline: none; border-radius: 2px;
  min-height: 0; padding: 1px 3px; }
entry.pg-entry:hover { background-color: rgba(0,0,0,.045); }
entry.pg-entry:focus-within { background-color: alpha({PRIMARY}, .13); }
entry.pg-entry text, textview.pg-text text { color: #000000; background: transparent; caret-color: #000000; }
entry.pg-entry text selection, textview.pg-text text selection { background-color: alpha({PRIMARY}, .35); color: #000000; }
entry.pg-entry placeholder, entry.pg-entry text placeholder { color: rgba(0,0,0,.38); }
textview.pg-text { background: transparent; color: #000000; padding: 1px 3px; margin: 0 -3px; border-radius: 2px; }
/* (the negative margin: text wraps at the printed width, not 6px short of it) */
textview.pg-text:hover { background-color: rgba(0,0,0,.035); }
textview.pg-text:focus-within { background-color: alpha({PRIMARY}, .10); }
.pg-placeholder, .pg-paper label.pg-placeholder { color: rgba(0,0,0,.38); padding: 1px 4px; }  /* not the paper's black */
.pg-block { border-radius: 3px; }
.pg-block:hover { outline: 1px dashed rgba(0,0,0,.28); outline-offset: 0; }
.pg-block.selected { outline: 2px solid {PRIMARY}; outline-offset: 0; }
.pg-move { opacity: 0; color: {PRIMARY}; margin-left: -20px; background: #ffffff; border-radius: 4px; }
.pg-paper .pg-move label.icon { color: {PAPER_ACCENT}; }  /* on white also where it overhangs the dark desk */
.pg-block:hover .pg-move, .pg-block.selected .pg-move { opacity: 1; }
button.menu-row.chosen { background: alpha({PRIMARY}, .22); }
.pg-ghost { border: 2px dashed {PRIMARY}; background: alpha({PRIMARY}, .08); }
.pg-block.flash { outline: 3px solid {PRIMARY}; outline-offset: 3px; }
.pg-gap .pg-plus { opacity: 0; transition: opacity {FX_FAST}; }
/* a MenuButton draws through its inner button: colour that, or the theme's own (dark in dark mode) shows */
.pg-gap .pg-plus > button { min-width: 22px; min-height: 22px; padding: 0; border-radius: 11px;
  background: {PRIMARY}; color: {ON_PRIMARY}; box-shadow: none; }
.pg-gap .pg-plus > button .icon { font-size: 18px; min-width: 18px; color: {ON_PRIMARY}; }  /* not the panel it opens */
.pg-gap:hover .pg-plus, .pg-gap .pg-plus:checked { opacity: 1; }
entry.pg-entry.pg-signer, entry.pg-entry.pg-field-label { padding-left: 0; padding-right: 0; }
entry.pg-field-value { border-bottom: 1px dotted #000000; border-radius: 0; }
menubutton.pg-datepicker > button { background-color: transparent; color: #000000; border-bottom: 1px dotted #000000; border-radius: 0;
  min-height: 0; padding: 1px 4px; font-weight: 400; box-shadow: none; }
menubutton.pg-datepicker > button:hover { background-color: rgba(0,0,0,.045); }
menubutton.pg-datepicker .icon, menubutton.pg-datepicker label { color: #000000; }
.pg-sign-line { border-bottom: 1px solid #000000; }
/* ---- exact copy: bare boxes placed by position ---- */
.pg-block.pg-full, .pg-block.pg-full:hover, .pg-block.pg-full.selected { padding: 0; margin: 0; border: none; box-shadow: none; background: none; outline: none; }
menubutton.pg-number { margin-top: -16px; }
menubutton.pg-number > button { background: transparent; min-height: 18px; padding: 0 8px; border-radius: 9px; }
.pg-desk menubutton.pg-number label { color: {ON_SURFACE_VARIANT}; font-size: 11px; font-weight: 500; }
menubutton.pg-number > button:hover { background-color: alpha({ON_SURFACE}, .08); }
.pg-picture { outline: 1px dashed transparent; }
.pg-picture:hover, .pg-picture:focus, .pg-picture:focus-within { outline: 1.5px solid {PRIMARY}; }
.pg-handle { background: transparent; border-radius: 2px; }
.pg-picture:hover .pg-handle, .pg-picture:focus .pg-handle { background: {PRIMARY}; }
.pg-grip, .pg-hgrip { background: transparent; }
.pg-drawing:focus { outline: 2px solid {PRIMARY}; }
.pg-hgrip:hover, .pg-grip:hover, .pg-grip:focus-visible { background: alpha({PRIMARY}, .18); }
entry.pg-x, entry.pg-x:focus-within { background: transparent; color: #000000; border: none; border-radius: 0; padding: 0; margin: 0;
  min-height: 0; box-shadow: none; outline: none; }
entry.pg-x:hover { box-shadow: 0 0 0 1px rgba(0,0,0,.25); }
entry.pg-x:focus-within { box-shadow: 0 0 0 1.5px {PRIMARY}; background: rgba(255,255,255,.85); }
entry.pg-x-field { background: rgba(40,110,220,.09); }
entry.pg-x-cell { border: 1px solid #000000; padding: 0 2px; }
.pg-x-line { background: #000000; }
.pg-x-peek { background: #ffffff; }
menubutton.pg-x-pick > button { min-width: 0; min-height: 0; padding: 0; border-radius: 4px; background: alpha({PRIMARY}, .18); color: #000000; }
menubutton.pg-x-pick image { color: #000000; }
.pg-x-handle { background: {PRIMARY}; border-radius: 4px; min-width: 18px; min-height: 18px; }
.pg-paper .pg-x-handle .icon { color: {ON_PRIMARY}; font-size: 14px; min-width: 14px; margin-left: 2px; }
.pg-x-line.pg-x-picked { background: {PRIMARY}; }
.pg-x-moving entry.pg-x, .pg-x-moving .pg-x-line { box-shadow: 0 0 0 1px {PRIMARY}; }
.pg-spacer { border: 1px dashed transparent; border-radius: 3px; }
.pg-block:hover .pg-spacer, .pg-block.selected .pg-spacer { border-color: rgba(0,0,0,.3); }
.pg-spacer-label { color: rgba(0,0,0,.5); font-size: 11px; opacity: 0; }
.pg-block:hover .pg-spacer-label, .pg-block.selected .pg-spacer-label { opacity: 1; }
.pg-spacer-label > button { color: rgba(0,0,0,.65); background: #eeeeee; min-height: 0; padding: 1px 10px; }
entry.pg-cell { border-right: 1px solid #000000; border-bottom: 1px solid #000000; border-radius: 0; margin: 0; }
entry.pg-th { background-color: #e8e8e8; font-weight: 700; }
entry.pg-total { background-color: #f1f1f1; font-weight: 700; }
entry.pg-cell.cell-formula { color: #000000; }
entry.pg-cell.cell-error, entry.pg-cell.cell-error text { color: #b3261e; }
entry.pg-table-title { font-weight: 700; }
/* Cell states are painted *inside* the cell (a flat image over the shading, a ring for focus), so the ruled outline and the header and total
   shading always stay. Two classes in each selector outrank the general text-field hover and focus rules. */
entry.pg-entry.pg-cell, entry.pg-entry.pg-cell:hover, entry.pg-entry.pg-cell:focus-within {
  border-style: solid; border-color: #000000; border-width: 0 1px 1px 0; border-radius: 0; background-color: transparent; }
entry.pg-entry.pg-th, entry.pg-entry.pg-th:hover, entry.pg-entry.pg-th:focus-within { background-color: #e8e8e8; }
/* each cell draws its own outer lines, so a narrower table has no frame over the empty room */
entry.pg-entry.pg-cell.pg-top, entry.pg-entry.pg-cell.pg-top:hover, entry.pg-entry.pg-cell.pg-top:focus-within { border-top-width: 1px; }
entry.pg-entry.pg-cell.pg-left, entry.pg-entry.pg-cell.pg-left:hover, entry.pg-entry.pg-cell.pg-left:focus-within { border-left-width: 1px; }
entry.pg-entry.pg-total, entry.pg-entry.pg-total:hover, entry.pg-entry.pg-total:focus-within { background-color: #f1f1f1; }
entry.pg-entry.pg-cell:hover { background-image: linear-gradient(alpha({PRIMARY}, .10), alpha({PRIMARY}, .10)); }
entry.pg-entry.pg-cell.pg-ref { box-shadow: inset 0 0 0 2px #2f6fde; background-image: linear-gradient(alpha(#2f6fde, .10), alpha(#2f6fde, .10)); }
entry.pg-entry.pg-cell.pg-sel { background-image: linear-gradient(alpha({PRIMARY}, .28), alpha({PRIMARY}, .28)); }
entry.pg-entry.pg-cell:focus-within { box-shadow: inset 0 0 0 2px {PRIMARY}; }
entry.pg-entry.pg-x-cell, entry.pg-entry.pg-x-cell:hover, entry.pg-entry.pg-x-cell:focus-within {
  border: 1px solid #000000; border-radius: 0; background-color: transparent; }
entry.pg-entry.pg-x-cell:hover { background-image: linear-gradient(alpha({PRIMARY}, .10), alpha({PRIMARY}, .10)); }
entry.pg-entry.pg-x-cell:focus-within { box-shadow: inset 0 0 0 2px {PRIMARY}; }
popover spinbutton { background-color: {SURFACE_CONTAINER_LOWEST}; }
popover spinbutton, popover spinbutton text, .pg-paper popover spinbutton text, popover entry text { color: {ON_SURFACE}; caret-color: {ON_SURFACE}; }
.pg-table .formula-address { color: {PRIMARY_TEXT}; }
.spell-card { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 8px; padding: 10px 12px; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
.spell-word { font-size: 16px; font-weight: 700; }
.resize-handle { background: transparent; transition: background-color {FX_FAST}; border-radius: 3px; }
.resize-handle:hover, .resize-handle:focus-visible { background: alpha({PRIMARY}, .35); }
menubutton.pg-sign-pad > button { background: transparent; border: none; border-bottom: 1px solid #000000; border-radius: 0;
  padding: 0; min-height: 0; box-shadow: none; }
menubutton.pg-sign-pad > button:hover { background-color: rgba(0,0,0,.045); }
.pg-paper label.pg-sign-hint { color: rgba(0,0,0,.58); font-size: 11px; opacity: 0; }
menubutton.pg-sign-pad > button:hover label.pg-sign-hint, menubutton.pg-sign-pad > button:focus-visible label.pg-sign-hint { opacity: 1; }
popover button.sig-card { background-color: #ffffff; border-radius: 10px; padding: 2px 8px 2px 2px; min-height: 56px; }
popover button.sig-card label, .pg-paper popover button.sig-card label { color: #555555; }
popover button.sig-card:hover { box-shadow: 0 0 0 2px {PRIMARY}; }
.sign-pad { border-radius: 10px; }
scale highlight { background-color: {PRIMARY}; }
scale slider { background-color: {PRIMARY}; }
.grid-pick { background: {OUTLINE_VARIANT}; border-radius: 3px; min-width: 16px; min-height: 16px; transition: background-color {FX_FAST}; }
.grid-pick.on { background: {PRIMARY}; }
popover button.menu-row { background-color: transparent; color: {ON_SURFACE}; min-height: 26px; min-width: 0; padding: 0 8px; box-shadow: none;
  border-radius: 4px; font-size: 13px; font-weight: 500; }
popover button.menu-row:hover { background-color: alpha({ON_SURFACE}, .10); }
popover button.menu-row .icon { font-size: 18px; min-width: 18px; }
popover menubutton.menu-sub > button { background-color: transparent; color: {ON_SURFACE}; min-height: 26px; padding: 0 8px; box-shadow: none;
  border-radius: 4px; font-size: 13px; font-weight: 500; }
popover menubutton.menu-sub > button:hover { background-color: alpha({ON_SURFACE}, .10); }
popover menubutton.menu-sub .icon { font-size: 18px; min-width: 18px; }

/* ---- Document tabs: slim ---- */
tabbar .box { background: transparent; box-shadow: none; padding: 0 6px; min-height: 0; }
tabbar tabbox { padding: 1px 0; min-height: 0; background: transparent; }
tabbar tabbox > tabboxchild, tabbar tabbox > separator { margin: 0; padding: 0; min-height: 0; }
tabbar tabbox > tabboxchild > tab, tabbar tabbox tab, tabbar > revealer > box > scrolledwindow > tabbox > tab {
  min-height: 0; padding: 2px 8px; margin: 0 1px; }
tabbar tab { min-height: 24px; padding: 0 8px; margin: 0; border-radius: 6px 6px 0 0; font-weight: 500; font-size: 13px; }
tabbar tab:selected { background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; box-shadow: inset 0 2px 0 {PRIMARY}; }
tabbar tab button { box-shadow: none; background-color: transparent; }
tabbar tab button, tabbar .end-action button { min-height: 22px; min-width: 22px; padding: 0; }
tabbar .end-action, tabbar .start-action { padding: 0 2px; margin: 0; min-height: 0; }

/* ---- Ribbon: tabs with an accent underline, then one line of flat tools ---- */
.ribbon-box { background: {SURFACE_CONTAINER_LOW}; border-bottom: 1px solid {OUTLINE_VARIANT}; padding: 0 8px 4px 8px; }
.rb-tabs { min-height: 34px; padding: 2px 0 0 0; }
button.rb-file { background-color: {PRIMARY}; color: {ON_PRIMARY}; box-shadow: none; border-radius: 4px; min-height: 26px;
  padding: 0 14px; margin: 4px 6px 4px 0; font-weight: 600; font-size: 13px; }
button.rb-file:hover { background-color: {PRIMARY_HOVER}; }
button.rb-tab { background-color: transparent; color: {ON_SURFACE_VARIANT}; box-shadow: none; border-radius: 4px 4px 0 0;
  min-height: 30px; padding: 0 12px; font-weight: 500; font-size: 13px; }
button.rb-tab:hover { background-color: alpha({ON_SURFACE}, .06); color: {ON_SURFACE}; }
button.rb-tab:checked { color: {PRIMARY_TEXT}; font-weight: 600; box-shadow: inset 0 -3px 0 {PRIMARY}; background-color: transparent; }
button.rb-tab.rb-context { color: {PRIMARY_TEXT}; background-color: alpha({PRIMARY}, .10); }
button.rb-tab.rb-context:checked { background-color: alpha({PRIMARY}, .16); }
.ribbon { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 8px; padding: 4px 4px 0 4px; box-shadow: 0 0 0 1px {OUTLINE_VARIANT}, 0 1px 3px {SHADOW_M}; }
.rb-group { padding: 0 6px; border-right: 1px solid {OUTLINE_VARIANT}; margin: 2px 0; }
.rb-group:last-child { border-right: none; }
.rb-body { min-height: 72px; }
.ribbon.compact .rb-body { min-height: 0; }
.rb-caption { font-size: 11px; color: {ON_SURFACE_VARIANT}; margin: 1px 0 3px 0; }
button.rb-big, menubutton.rb-big > button { background-color: transparent; color: {ON_SURFACE}; border-radius: 4px; box-shadow: none;
  min-width: 24px; min-height: 24px; padding: 0 5px; font-weight: 400; }
button.rb-big .icon, menubutton.rb-big .icon { font-size: 17px; min-width: 17px; color: {PRIMARY_TEXT}; }
button.rb-big.rb-icon .icon { color: {ON_SURFACE}; }
button.rb-large, menubutton.rb-large > button { min-width: 48px; padding: 4px 6px 2px 6px; }
button.rb-big .icon.rb-icon-l, menubutton.rb-big .icon.rb-icon-l { font-size: 30px; min-width: 30px; min-height: 34px; }
/* icon-only (narrow window): every tool exactly the same box, whatever its glyph's own width */
.ribbon.compact button.rb-big, .ribbon.compact menubutton.rb-big > button { padding: 0 4px; min-width: 26px; }
.ribbon.compact button.rb-big .icon.rb-icon-l, .ribbon.compact menubutton.rb-big .icon.rb-icon-l { font-size: 17px; min-width: 17px; min-height: 0; }
button.rb-big:hover, menubutton.rb-big > button:hover { background-color: alpha({ON_SURFACE}, .07); }
button.rb-big:checked, menubutton.rb-big > button:checked { background-color: alpha({PRIMARY}, .16); color: {ON_SURFACE}; }
button.rb-big:disabled { opacity: .38; }
.rb-label { font-size: 12px; font-weight: 400; }
button.rb-swatch { padding: 2px; min-width: 0; min-height: 0; border-radius: 6px; background: transparent; }
button.rb-swatch:hover { background-color: alpha({ON_SURFACE}, .08); }
button.rb-swatch.chosen { box-shadow: inset 0 0 0 2px {PRIMARY}; }
button.rb-symbol { min-width: 34px; min-height: 34px; padding: 0; font-size: 16px; }
menubutton.rb-launcher > button { min-width: 16px; min-height: 16px; padding: 0; margin: 0 0 2px 2px; background: transparent; box-shadow: none; }
menubutton.rb-launcher .icon { font-size: 13px; min-width: 13px; color: {ON_SURFACE_VARIANT}; }
menubutton.rb-launcher > button:hover { background-color: alpha({ON_SURFACE}, .08); }
button.rb-style { background-color: {SURFACE_CONTAINER_LOWEST}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; border-radius: 3px;
  min-width: 76px; min-height: 52px; padding: 2px 8px; }
button.rb-style:hover { box-shadow: inset 0 0 0 1px {PRIMARY}; background-color: alpha({PRIMARY}, .05); }
button.rb-style:checked { box-shadow: inset 0 0 0 2px {PRIMARY}; background-color: alpha({PRIMARY}, .08); }
button.rb-style:disabled { opacity: .5; }
button.rb-primary { background-color: {PRIMARY}; color: {ON_PRIMARY}; border-radius: 4px; box-shadow: none; min-height: 26px;
  padding: 0 12px; font-weight: 600; font-size: 13px; }
button.rb-primary:hover { background-color: {PRIMARY_HOVER}; }
button.rb-primary .icon, button.rb-primary label { color: {ON_PRIMARY}; }
button.rb-primary .icon { font-size: 18px; min-width: 18px; }
/* ---- Status bar ---- */
.statusbar { background: {SURFACE_CONTAINER_LOW}; border-top: 1px solid {OUTLINE_VARIANT}; padding: 0 10px; min-height: 26px; }
.statusbar label { color: {ON_SURFACE_VARIANT}; }
.statusbar button.rb-big { min-height: 22px; min-width: 22px; padding: 0 4px; }
.statusbar button.rb-big .icon { font-size: 16px; min-width: 16px; color: {ON_SURFACE_VARIANT}; }
.statusbar button.rb-big label { font-size: 12px; color: {ON_SURFACE_VARIANT}; }
.statusbar scale { margin: 0 2px; padding: 0; }
/* ---- PDF editor ---- */
.pdf-page { background: #ffffff; box-shadow: 0 0 0 1px rgba(0,0,0,.06), 0 2px 6px {SHADOW_M}; }
.pdf-page:focus-visible { outline: 2px solid {PRIMARY}; }
.pdf-rail { background: {SURFACE_CONTAINER_LOW}; border-right: 1px solid {OUTLINE_VARIANT}; }
list.pdf-thumbs { background: transparent; }
list.pdf-thumbs > row { border-radius: 6px; margin: 2px 8px; }
list.pdf-thumbs > row:selected { background-color: alpha({PRIMARY}, .16); }
.pdf-thumb { background: #ffffff; box-shadow: 0 0 0 1px {OUTLINE_VARIANT}; }
.pdf-side { background: {SURFACE_CONTAINER_LOW}; border-left: 1px solid {OUTLINE_VARIANT}; }
.pdf-switch button { min-height: 26px; padding: 0 8px; font-size: 12px; }
button.pdf-tool, button.pdf-comment { background-color: transparent; box-shadow: none; border-radius: 6px; padding: 8px 8px; }
button.pdf-tool:hover, button.pdf-comment:hover { background-color: alpha({ON_SURFACE}, .06); }
button.pdf-comment { background-color: {SURFACE_CONTAINER_LOWEST}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
button.pdf-comment.chosen { box-shadow: inset 0 0 0 2px {PRIMARY}; }
.cmp-page { padding: 10px 12px; border-radius: 8px; background-color: {SURFACE_CONTAINER_LOWEST}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
.cmp-page label.cmp-old, .cmp-page label.cmp-new, .cmp-page label.cmp-same { padding: 2px 8px; border-radius: 4px; }
.cmp-page label.cmp-old { background-color: alpha(#d32f2f, .14); }
.cmp-page label.cmp-new { background-color: alpha(#2e7d32, .16); }
.cmp-page label.cmp-same { color: {ON_SURFACE_VARIANT}; }
.pdf-tool-icon { font-size: 22px; min-width: 24px; color: {PRIMARY_TEXT}; }
.pdf-tool-name { font-weight: 600; font-size: 13px; }
/* ---- Home (File) ---- */
.home { background: {SURFACE_CONTAINER_LOWEST}; }
.home-nav { background: {PRIMARY}; padding: 12px 8px; min-width: 210px; }
button.home-nav-item { background-color: transparent; color: {ON_PRIMARY}; box-shadow: none; border-radius: 4px; min-height: 36px;
  padding: 0 12px; font-weight: 500; }
button.home-nav-item:hover { background-color: alpha({ON_PRIMARY}, .14); }
button.home-nav-item.chosen { background-color: alpha({ON_PRIMARY}, .22); }
button.home-nav-item label, button.home-nav-item .icon { color: {ON_PRIMARY}; }
button.home-tile { background-color: transparent; box-shadow: none; padding: 6px; border-radius: 6px; min-width: 0; }
button.home-tile:hover { background-color: {SURFACE_CONTAINER_HIGH}; }
.home-sheet { background: #ffffff; box-shadow: 0 0 0 1px {OUTLINE_VARIANT}; border-radius: 2px; }
.home-sheet .icon { color: {PAPER_ACCENT}; }
button.home-tile:hover .home-sheet { box-shadow: 0 0 0 2px {PRIMARY}; }
list.home-recent { background: transparent; }
list.home-recent > row { border-radius: 4px; }
list.home-recent > row:hover { background-color: {SURFACE_CONTAINER_HIGH}; }
.home-recent-row { padding: 8px 10px; }
.home-recent-row .icon { color: {PRIMARY_TEXT}; }
checkbutton > check:checked, checkbutton > check:indeterminate { background-color: {PRIMARY}; color: {ON_PRIMARY}; }
.rb-zoom { font-size: 12px; }
dropdown.rb-drop > button { min-height: 24px; padding: 0 6px; border-radius: 3px; font-size: 12px; font-weight: 400;
  background-color: {SURFACE_CONTAINER_LOWEST}; color: {ON_SURFACE}; box-shadow: inset 0 0 0 1px {OUTLINE_VARIANT}; }
button.ink { min-width: 24px; min-height: 24px; padding: 0; border-radius: 12px; }
button.ink-000000 { background-color: #000000; } button.ink-555555 { background-color: #555555; }
button.ink-8a8a8a { background-color: #8a8a8a; } button.ink-c00000 { background-color: #c00000; }
button.ink-d96a00 { background-color: #d96a00; } button.ink-1e7a34 { background-color: #1e7a34; }
button.ink-0b61a4 { background-color: #0b61a4; } button.ink-1f3a93 { background-color: #1f3a93; }
button.ink-6a1b9a { background-color: #6a1b9a; }

/* Table editor */
.sheet entry.cell { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 4px; min-height: 34px; padding: 0 8px; min-width: 90px; font-size: 14px; }
.sheet entry.cell:focus-within { box-shadow: 0 0 0 2px {PRIMARY}; background: {SURFACE_CONTAINER_HIGHEST}; }
.sheet entry.header-cell { background: {PRIMARY_CONTAINER}; color: {ON_PRIMARY_CONTAINER}; font-weight: 700; }
.sheet entry.header-cell:focus-within { background: {PRIMARY_CONTAINER}; }
.sheet entry.cell-formula { color: {PRIMARY_TEXT}; }
.sheet entry.cell-error { color: {ERROR}; }
.sheet entry.total-cell { background: {TERTIARY_CONTAINER}; color: {ON_TERTIARY_CONTAINER}; font-weight: 700; }
entry.formula-bar { font-family: monospace; font-size: 14px; border-radius: 4px; min-height: 32px; }
.formula-address { background: {SURFACE_CONTAINER_HIGH}; border-radius: 4px; min-height: 32px; font-weight: 700; font-size: 14px; color: {PRIMARY_TEXT}; padding: 0 8px; }

popover > contents, popover.menu > contents { background: {SURFACE_CONTAINER_LOWEST}; border-radius: 8px; color: {ON_SURFACE}; box-shadow: 0 0 0 1px {OUTLINE_VARIANT}, 0 8px 24px {SHADOW_M}; }
/* popovers opened from the page are its children, so the paper's black ink must not reach into them */
popover label, .pg-paper popover label, popover .icon, .pg-paper popover .icon { color: {ON_SURFACE}; }
popover button.tile { background-color: {SURFACE_CONTAINER_LOW}; color: {ON_SURFACE}; }
popover button.tile label, popover button.tile .icon, .pg-paper popover button.tile label, .pg-paper popover button.tile .icon { color: {ON_SURFACE}; }
popover button.filled label, popover button.filled .icon, .pg-paper popover button.filled label { color: {ON_PRIMARY}; }
popover .dim, .pg-paper popover label.dim { color: {ON_SURFACE_VARIANT}; }
switch { background-color: {SURFACE_CONTAINER_HIGHEST}; }
switch:checked { background-color: {PRIMARY}; }
switch slider { background-color: {OUTLINE}; }
switch:checked slider { background-color: {ON_PRIMARY}; }
tooltip, tooltip.background { background: {INVERSE_SURFACE}; color: {INVERSE_ON_SURFACE}; border-radius: 4px; }
tooltip label { color: {INVERSE_ON_SURFACE}; }
scrollbar, scrollbar trough { background: transparent; border: none; box-shadow: none; }
scrollbar slider { background: {OUTLINE_VARIANT}; border-radius: 4px; min-width: 4px; min-height: 4px; margin: 0; border: 2px solid transparent; }
separator { background: {OUTLINE_VARIANT}; min-height: 1px; min-width: 1px; }
"""

_TOKEN = re.compile(r"\{([A-Z][A-Z_]+)\}")

# Sizes follow the user's text size: fonts in pt, and control sizes/spacing/radii in rem (1rem = the window's
# 10.5pt = 14px font). With a bigger system text scale the buttons, pills and rows grow together instead of
# the text outgrowing fixed-pixel boxes. The paper in the page view is the exception: it is a print preview
# and is scaled by its own zoom (see ui/page/metrics.py).
ROOT_PX = 14.0
_SCALED = {"min-height", "min-width", "padding", "padding-top", "padding-bottom", "padding-left", "padding-right",
           "margin", "margin-top", "margin-bottom", "margin-left", "margin-right", "border-radius"}
_UNSCALED_SELECTORS = ("pg-", "sk-", "grid-pick", "logo-preview")
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_PX = re.compile(r"(-?\d*\.?\d+)px")


def _fmt(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".")


SIZES = {"compact": 0.89, "default": 1.0, "large": 1.11}  # AppEntries' steps


def scale_css(css: str, factor: float = 1.0) -> str:
    """`factor` is the Size preference: fonts, control sizes and spacing together; the paper is left alone."""
    def rule(m: re.Match) -> str:
        selector, body = m.group(1), m.group(2)
        if any(k in selector for k in _UNSCALED_SELECTORS):
            return m.group(0)
        out = []
        for decl in body.split(";"):
            if ":" not in decl:
                out.append(decl)
                continue
            prop, _, value = decl.partition(":")
            name = prop.strip()
            if name == "font-size":
                value = _PX.sub(lambda p: f"{_fmt(float(p.group(1)) * 0.75 * factor)}pt", value)
            elif name in _SCALED:
                value = _PX.sub(lambda p: f"{_fmt(float(p.group(1)) * factor / ROOT_PX)}rem" if float(p.group(1)) else "0", value)
            out.append(f"{prop}:{value}")
        return f"{selector}{{{';'.join(out)}}}"

    return _RULE.sub(rule, re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def build_css(palette: dict[str, str], factor: float = 1.0) -> str:
    swatches = "\n".join(f"button.swatch-{h} {{ background-color: #{h}; color: #{h}; }}" for h, _ in theme.ACCENTS)
    values = {**palette, **motion.tokens(), "FONT": FONT, "ICON": ICON, "SWATCHES": swatches}
    # SWATCHES contains braces of its own, so substitute it last and in one pass.
    return scale_css(_TOKEN.sub(lambda m: values.get(m.group(1), m.group(0)), CSS), factor)


class Style:
    """Owns the application CssProvider; call apply() when the accent or dark/light changes."""

    def __init__(self) -> None:
        self.provider = Gtk.CssProvider()
        self.errors: list[str] = []  # CSS the parser rejected (tests assert this stays empty)
        self.provider.connect("parsing-error", lambda _p, section, err: self.errors.append(f"{section.to_string()}: {err.message}"))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def apply(self, seed: str, dark: bool, preset: str = "", size: str = "default") -> None:
        self.provider.load_from_string(build_css(theme.palette(seed, dark, preset), SIZES.get(size, 1.0)))
