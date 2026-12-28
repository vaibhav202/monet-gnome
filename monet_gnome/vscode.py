"""VS Code theming from Monet's canonical ThemeDocument.

VS Code loads color themes from extensions.  Monet writes a small theme-only
extension (two native color theme JSON files plus a package manifest) into the
user extensions directory and selects the matching theme in ``settings.json``,
preserving comments, trailing commas and unrelated settings.  Light and dark
variants are always generated, so re-applying after a system mode change only
updates the selection.
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import colors, paths
from .jsonc import parse_jsonc, remove_property, set_property
from .state import State
from .theme_document import ModeTheme, ThemeDocument
from .util import atomic_write, read_text

THEME_PUBLISHER = "vaibhav202"
THEME_EXTENSION_NAME = "monet-theme"
THEME_VERSION = "1.0.0"
THEME_EXTENSION_ID = f"{THEME_PUBLISHER}.{THEME_EXTENSION_NAME}"
THEME_DIR_NAME = f"{THEME_EXTENSION_ID}-{THEME_VERSION}"
# Earlier releases used a neutral publisher; migrate that folder and
# registry entry away on apply/reset.
LEGACY_THEME_PUBLISHER = "monet-gnome"
LEGACY_THEME_EXTENSION_ID = f"{LEGACY_THEME_PUBLISHER}.{THEME_EXTENSION_NAME}"
LEGACY_THEME_DIR_PREFIX = f"{LEGACY_THEME_EXTENSION_ID}-"
_OUR_EXTENSION_IDS = (THEME_EXTENSION_ID.lower(), LEGACY_THEME_EXTENSION_ID.lower())
LIGHT_THEME = "Monet Light"
DARK_THEME = "Monet Dark"
SETTINGS_THEME_KEY = "workbench.colorTheme"
SETTINGS_AUTODETECT_KEY = "window.autoDetectColorScheme"
STATE_PREFIX = "vscode.settings:"


@dataclass(frozen=True)
class Target:
    name: str
    settings: Path
    extensions: Path


# ---------------------------------------------------------------------------
# Installation discovery


def _home() -> Path:
    return Path.home()


def targets() -> list[Target]:
    """Return detected VS Code-compatible installations and their paths."""
    home = _home()
    config_home = paths.CONFIG_HOME
    found: list[Target] = []

    for name, config_name, extensions_name, binary in (
        ("VS Code", "Code", ".vscode", "code"),
        ("VS Code Insiders", "Code - Insiders", ".vscode-insiders", "code-insiders"),
        ("Code - OSS", "Code - OSS", ".vscode-oss", "code-oss"),
        ("VSCodium", "VSCodium", ".vscode-oss", "codium"),
    ):
        settings = config_home / config_name / "User" / "settings.json"
        extensions = home / extensions_name / "extensions"
        if settings.parent.is_dir() or shutil.which(binary):
            found.append(Target(name, settings, extensions))

    for name, app_id, config_name in (
        ("VS Code (Flatpak)", "com.visualstudio.code", "Code"),
        ("VS Code Insiders (Flatpak)", "com.visualstudio.code.insiders", "Code - Insiders"),
        ("Code - OSS (Flatpak)", "com.visualstudio.code.oss", "Code - OSS"),
        ("VSCodium (Flatpak)", "com.vscodium.codium", "VSCodium"),
    ):
        base = home / ".var" / "app" / app_id
        settings = base / "config" / config_name / "User" / "settings.json"
        extensions = base / "data" / "vscode" / "extensions"
        if base.is_dir() or settings.parent.is_dir():
            found.append(Target(name, settings, extensions))

    snap_base = home / "snap" / "code"
    settings = snap_base / "current" / ".config" / "Code" / "User" / "settings.json"
    extensions = snap_base / "current" / ".vscode" / "extensions"
    if snap_base.is_dir() or settings.parent.is_dir():
        found.append(Target("VS Code (Snap)", settings, extensions))

    unique: list[Target] = []
    seen: set[tuple[Path, Path]] = set()
    for target in found:
        key = (target.settings, target.extensions)
        if key not in seen:
            seen.add(key)
            unique.append(target)
    return unique


def available() -> tuple[bool, str]:
    found = targets()
    if not found:
        return False, "VS Code is not installed"
    return True, f"Monet light/dark theme extension · {len(found)} installation(s)"


def has_state(state: State) -> bool:
    markers = (f"/{THEME_DIR_NAME}/", f"/{LEGACY_THEME_DIR_PREFIX}")
    if any(
        marker in key
        for key in state.data.get("files", {})
        for marker in markers
    ):
        return True
    return any(
        key.startswith(STATE_PREFIX) for key in state.data.get("original", {})
    )


# ---------------------------------------------------------------------------
# Theme rendering


def _alpha(value: str, alpha: str) -> str:
    return f"#{value.lstrip('#').lower()}{alpha.lower()}"


def _mix(first: str, second: str, amount: float) -> str:
    first_rgb = colors.hex_to_rgb(first)
    second_rgb = colors.hex_to_rgb(second)
    mixed = tuple(
        round(a * (1.0 - amount) + b * amount)
        for a, b in zip(first_rgb, second_rgb)
    )
    return colors.rgb_to_hex(*mixed)


def _ui_colors(theme: ModeTheme) -> dict[str, str]:
    ui = theme.ui
    terminal = theme.terminal
    accent_hover = _mix(ui["accent"], ui["on_accent"], 0.12)
    selection = ui["selection"]
    colors_map: dict[str, str] = {
        "focusBorder": ui["border_focus"],
        "foreground": ui["on_surface"],
        "descriptionForeground": ui["on_surface_variant"],
        "disabledForeground": ui["on_surface_variant"],
        "errorForeground": ui["error"],
        "icon.foreground": ui["on_surface_variant"],
        "widget.shadow": ui["shadow"],
        "selection.background": selection,
        "textLink.foreground": ui["link"],
        "textLink.activeForeground": ui["accent"],
        "textPreformat.foreground": ui["secondary"],
        "textBlockQuote.background": ui["surface_container"],
        "textBlockQuote.border": ui["outline_variant"],
        "activityBar.background": ui["surface_low"],
        "activityBar.foreground": ui["on_surface"],
        "activityBar.inactiveForeground": ui["on_surface_variant"],
        "activityBar.activeBorder": ui["accent"],
        "activityBar.border": ui["outline_variant"],
        "activityBarBadge.background": ui["accent"],
        "activityBarBadge.foreground": ui["on_accent"],
        "sideBar.background": ui["surface_low"],
        "sideBar.foreground": ui["on_surface"],
        "sideBar.border": ui["outline_variant"],
        "sideBarTitle.foreground": ui["on_surface"],
        "sideBarSectionHeader.background": ui["surface_container"],
        "sideBarSectionHeader.foreground": ui["on_surface"],
        "sideBarSectionHeader.border": ui["outline_variant"],
        "statusBar.background": ui["surface_container"],
        "statusBar.foreground": ui["on_surface"],
        "statusBar.border": ui["outline_variant"],
        "statusBar.noFolderBackground": ui["surface_container"],
        "statusBar.debuggingBackground": ui["warning"],
        "statusBar.debuggingForeground": ui["on_warning"],
        "statusBarItem.hoverBackground": ui["surface_high"],
        "statusBarItem.activeBackground": ui["surface_highest"],
        "statusBarItem.remoteBackground": ui["accent"],
        "statusBarItem.remoteForeground": ui["on_accent"],
        "titleBar.activeBackground": ui["background"],
        "titleBar.activeForeground": ui["on_surface"],
        "titleBar.inactiveBackground": ui["surface_low"],
        "titleBar.inactiveForeground": ui["on_surface_variant"],
        "titleBar.border": ui["outline_variant"],
        "editorGroupHeader.tabsBackground": ui["surface_low"],
        "editorGroupHeader.tabsBorder": ui["outline_variant"],
        "editorGroupHeader.noTabsBackground": ui["surface_low"],
        "editorGroup.border": ui["outline_variant"],
        "editorGroup.dropBackground": _alpha(ui["accent"], "33"),
        "tab.activeBackground": ui["surface"],
        "tab.activeForeground": ui["on_surface"],
        "tab.unfocusedActiveForeground": ui["on_surface"],
        "tab.inactiveBackground": ui["surface_low"],
        "tab.inactiveForeground": ui["on_surface_variant"],
        "tab.hoverBackground": ui["surface_container"],
        "tab.border": ui["outline_variant"],
        "tab.activeBorderTop": ui["accent"],
        "tab.unfocusedActiveBorderTop": ui["outline_variant"],
        "tab.activeModifiedBorder": ui["warning"],
        "tab.inactiveModifiedBorder": ui["warning"],
        "tab.unfocusedActiveModifiedBorder": ui["warning"],
        "tab.unfocusedInactiveModifiedBorder": ui["warning"],
        "tab.lastPinnedBorder": ui["outline_variant"],
        "editor.background": ui["surface_lowest"],
        "editor.foreground": ui["on_surface"],
        "editor.lineHighlightBackground": ui["surface_low"],
        "editor.lineHighlightBorder": _alpha(ui["surface_low"], "00"),
        "editor.selectionBackground": selection,
        "editor.selectionForeground": ui["selection_foreground"],
        "editor.inactiveSelectionBackground": _alpha(selection, "80"),
        "editor.selectionHighlightBackground": _alpha(ui["accent"], "33"),
        "editor.wordHighlightBackground": _alpha(ui["accent"], "33"),
        "editor.wordHighlightStrongBackground": _alpha(ui["tertiary"], "44"),
        "editor.findMatchBackground": _alpha(ui["warning"], "66"),
        "editor.findMatchHighlightBackground": _alpha(ui["warning"], "33"),
        "editor.findRangeHighlightBackground": _alpha(ui["surface_high"], "80"),
        "editor.hoverHighlightBackground": _alpha(ui["accent"], "26"),
        "editorLink.activeForeground": ui["accent"],
        "editorCursor.foreground": ui["accent"],
        "editorLineNumber.foreground": ui["on_surface_variant"],
        "editorLineNumber.activeForeground": ui["on_surface"],
        "editorGutter.background": ui["surface_lowest"],
        "editorGutter.addedBackground": ui["success"],
        "editorGutter.modifiedBackground": ui["warning"],
        "editorGutter.deletedBackground": ui["error"],
        "editorWhitespace.foreground": ui["outline_variant"],
        "editorIndentGuide.background1": _alpha(ui["outline_variant"], "66"),
        "editorIndentGuide.activeBackground1": ui["outline"],
        "editorRuler.foreground": ui["outline_variant"],
        "editorBracketMatch.background": _alpha(ui["accent"], "33"),
        "editorBracketMatch.border": ui["accent"],
        "editorOverviewRuler.border": ui["outline_variant"],
        "editorWidget.background": ui["surface_container"],
        "editorWidget.foreground": ui["on_surface"],
        "editorWidget.border": ui["outline_variant"],
        "editorSuggestWidget.background": ui["surface_container"],
        "editorSuggestWidget.border": ui["outline_variant"],
        "editorSuggestWidget.foreground": ui["on_surface"],
        "editorSuggestWidget.selectedBackground": ui["surface_high"],
        "editorSuggestWidget.highlightForeground": ui["accent"],
        "editorHoverWidget.background": ui["surface_container"],
        "editorHoverWidget.border": ui["outline_variant"],
        "editorHoverWidget.foreground": ui["on_surface"],
        "editorGhostText.foreground": ui["on_surface_variant"],
        "editorError.foreground": ui["error"],
        "editorWarning.foreground": ui["warning"],
        "editorInfo.foreground": ui["link"],
        "editorHint.foreground": ui["on_surface_variant"],
        "peekView.border": ui["accent"],
        "peekViewEditor.background": ui["surface_low"],
        "peekViewEditor.matchHighlightBackground": _alpha(ui["warning"], "44"),
        "peekViewResult.background": ui["surface_container"],
        "peekViewResult.fileForeground": ui["on_surface"],
        "peekViewResult.lineForeground": ui["on_surface_variant"],
        "peekViewResult.matchHighlightBackground": _alpha(ui["warning"], "44"),
        "peekViewResult.selectionBackground": ui["surface_high"],
        "peekViewResult.selectionForeground": ui["on_surface"],
        "peekViewTitle.background": ui["surface_container"],
        "peekViewTitleLabel.foreground": ui["on_surface"],
        "peekViewTitleDescription.foreground": ui["on_surface_variant"],
        "panel.background": ui["surface_low"],
        "panel.border": ui["outline_variant"],
        "panelTitle.activeForeground": ui["on_surface"],
        "panelTitle.inactiveForeground": ui["on_surface_variant"],
        "panelTitle.activeBorder": ui["accent"],
        "panelInput.border": ui["outline_variant"],
        "panelSection.border": ui["outline_variant"],
        "panelSectionHeader.background": ui["surface_container"],
        "panelSectionHeader.foreground": ui["on_surface"],
        "terminal.background": terminal["background"],
        "terminal.foreground": terminal["foreground"],
        "terminalCursor.foreground": terminal["cursor"],
        "terminalCursor.background": terminal["cursor_foreground"],
        "terminal.selectionBackground": terminal["selection_background"],
        "terminal.selectionForeground": terminal["selection_foreground"],
        "terminal.inactiveSelectionBackground": _alpha(
            terminal["selection_background"], "80"
        ),
        "terminal.border": ui["outline_variant"],
        "input.background": ui["surface_container"],
        "input.foreground": ui["on_surface"],
        "input.border": ui["outline_variant"],
        "input.placeholderForeground": ui["on_surface_variant"],
        "inputOption.activeBackground": _alpha(ui["accent"], "33"),
        "inputOption.activeBorder": ui["accent"],
        "inputOption.activeForeground": ui["on_surface"],
        "inputValidation.errorBackground": ui["error_container"],
        "inputValidation.errorBorder": ui["error"],
        "inputValidation.warningBackground": ui["warning_container"],
        "inputValidation.warningBorder": ui["warning"],
        "inputValidation.infoBackground": ui["accent_container"],
        "inputValidation.infoBorder": ui["accent"],
        "dropdown.background": ui["surface_container"],
        "dropdown.foreground": ui["on_surface"],
        "dropdown.border": ui["outline_variant"],
        "button.background": ui["accent"],
        "button.foreground": ui["on_accent"],
        "button.hoverBackground": accent_hover,
        "button.secondaryBackground": ui["surface_high"],
        "button.secondaryForeground": ui["on_surface"],
        "button.secondaryHoverBackground": ui["surface_highest"],
        "button.separator": ui["outline_variant"],
        "badge.background": ui["accent"],
        "badge.foreground": ui["on_accent"],
        "progressBar.background": ui["accent"],
        "list.activeSelectionBackground": ui["surface_high"],
        "list.activeSelectionForeground": ui["on_surface"],
        "list.inactiveSelectionBackground": ui["surface_container"],
        "list.inactiveSelectionForeground": ui["on_surface"],
        "list.hoverBackground": ui["surface_container"],
        "list.hoverForeground": ui["on_surface"],
        "list.focusBackground": ui["accent_container"],
        "list.focusForeground": ui["on_accent_container"],
        "list.focusOutline": ui["accent"],
        "list.highlightForeground": ui["accent"],
        "list.dropBackground": _alpha(ui["accent"], "33"),
        "list.errorForeground": ui["error"],
        "list.warningForeground": ui["warning"],
        "listFilterWidget.background": ui["surface_container"],
        "listFilterWidget.outline": ui["accent"],
        "listFilterWidget.noMatchesOutline": ui["error"],
        "listFilterWidget.shadow": ui["shadow"],
        "menu.background": ui["surface_container"],
        "menu.foreground": ui["on_surface"],
        "menu.border": ui["outline_variant"],
        "menu.selectionBackground": ui["surface_high"],
        "menu.selectionForeground": ui["on_surface"],
        "menu.separatorBackground": ui["outline_variant"],
        "menubar.selectionBackground": ui["surface_high"],
        "menubar.selectionForeground": ui["on_surface"],
        "menubar.selectionBorder": ui["outline_variant"],
        "quickInput.background": ui["surface_container"],
        "quickInput.foreground": ui["on_surface"],
        "quickInputList.focusBackground": ui["surface_high"],
        "quickInputList.focusForeground": ui["on_surface"],
        "quickInputTitle.background": ui["surface_low"],
        "pickerGroup.foreground": ui["accent"],
        "pickerGroup.border": ui["outline_variant"],
        "notifications.background": ui["surface_container"],
        "notifications.foreground": ui["on_surface"],
        "notifications.border": ui["outline_variant"],
        "notificationCenterHeader.background": ui["surface_low"],
        "notificationCenterHeader.foreground": ui["on_surface"],
        "notificationCenter.border": ui["outline_variant"],
        "notificationsErrorIcon.foreground": ui["error"],
        "notificationsWarningIcon.foreground": ui["warning"],
        "notificationsInfoIcon.foreground": ui["link"],
        "scrollbar.shadow": ui["shadow"],
        "scrollbarSlider.background": _alpha(ui["outline"], "66"),
        "scrollbarSlider.hoverBackground": _alpha(ui["outline"], "99"),
        "scrollbarSlider.activeBackground": _alpha(ui["outline"], "cc"),
        "sash.hoverBorder": ui["accent"],
        "welcomePage.background": ui["surface_low"],
        "welcomePage.tileBackground": ui["surface_container"],
        "welcomePage.tileHoverBackground": ui["surface_high"],
        "welcomePage.buttonBackground": ui["accent"],
        "welcomePage.buttonHoverBackground": accent_hover,
        "welcomePage.buttonForeground": ui["on_accent"],
        "walkThrough.embeddedEditorBackground": ui["surface_low"],
        "debugToolBar.background": ui["surface_container"],
        "debugToolBar.border": ui["outline_variant"],
        "debugIcon.breakpointForeground": ui["error"],
        "debugIcon.startForeground": ui["success"],
        "debugIcon.stopForeground": ui["error"],
        "problemsErrorIcon.foreground": ui["error"],
        "problemsWarningIcon.foreground": ui["warning"],
        "problemsInfoIcon.foreground": ui["link"],
        "gitDecoration.addedResourceForeground": ui["success"],
        "gitDecoration.modifiedResourceForeground": ui["warning"],
        "gitDecoration.deletedResourceForeground": ui["error"],
        "gitDecoration.untrackedResourceForeground": ui["secondary"],
        "gitDecoration.ignoredResourceForeground": ui["on_surface_variant"],
        "gitDecoration.conflictingResourceForeground": ui["tertiary"],
        "gitDecoration.stageModifiedResourceForeground": ui["warning"],
        "gitDecoration.stageDeletedResourceForeground": ui["error"],
        "diffEditor.insertedTextBackground": _alpha(ui["success"], "33"),
        "diffEditor.removedTextBackground": _alpha(ui["error"], "33"),
        "diffEditor.insertedLineBackground": _alpha(ui["success"], "22"),
        "diffEditor.removedLineBackground": _alpha(ui["error"], "22"),
        "merge.currentHeaderBackground": _alpha(ui["accent"], "99"),
        "merge.currentContentBackground": _alpha(ui["accent"], "33"),
        "merge.incomingHeaderBackground": _alpha(ui["tertiary"], "99"),
        "merge.incomingContentBackground": _alpha(ui["tertiary"], "33"),
        # Additional default-theme keys across workbench chrome, agents,
        # chat, notebooks and settings surfaces.
        "actionBar.toggledBackground": ui["surface_high"],
        "activityBar.activeBackground": ui["surface_container"],
        "activityBar.activeFocusBorder": ui["accent"],
        "activityBarTop.activeBorder": ui["accent"],
        "activityBarTop.inactiveForeground": ui["on_surface_variant"],
        "activityErrorBadge.background": ui["error"],
        "activityErrorBadge.foreground": ui["on_error"],
        "activityWarningBadge.background": ui["warning"],
        "activityWarningBadge.foreground": ui["on_warning"],
        "agentStatusIndicator.background": ui["accent"],
        "agents.background": ui["surface_low"],
        "agentsBadge.background": ui["accent"],
        "agentsBadge.foreground": ui["on_accent"],
        "agentsChatInput.background": ui["surface_container"],
        "agentsChatInput.border": ui["outline_variant"],
        "agentsChatInput.focusBorder": ui["border_focus"],
        "agentsChatInput.foreground": ui["on_surface"],
        "agentsChatInput.placeholderForeground": ui["on_surface_variant"],
        "agentsGradient.tintColor": ui["accent"],
        "agentsNewSessionButton.background": _alpha(ui["surface_container"], "00"),
        "agentsNewSessionButton.border": ui["outline_variant"],
        "agentsNewSessionButton.foreground": ui["on_surface"],
        "agentsNewSessionButton.hoverBackground": _alpha(ui["on_surface"], "14"),
        "agentsPanel.background": ui["surface_low"],
        "agentsPanel.border": ui["outline_variant"],
        "agentsPanel.foreground": ui["on_surface"],
        "agentsUnreadBadge.background": ui["accent"],
        "agentsUnreadBadge.foreground": ui["on_accent"],
        "breadcrumb.activeSelectionForeground": ui["on_surface"],
        "breadcrumb.background": ui["surface_lowest"],
        "breadcrumb.focusForeground": ui["on_surface"],
        "breadcrumb.foreground": ui["on_surface_variant"],
        "breadcrumbPicker.background": ui["surface_container"],
        "browser.border": _alpha(ui["outline_variant"], "00"),
        "button.border": _alpha(ui["on_surface"], "1a"),
        "button.secondaryBorder": ui["outline_variant"],
        "charts.blue": ui["link"],
        "charts.foreground": ui["on_surface"],
        "charts.green": ui["success"],
        "charts.lines": _alpha(ui["on_surface_variant"], "80"),
        "charts.orange": _mix(ui["warning"], ui["error"], 0.5),
        "charts.purple": ui["secondary"],
        "charts.red": ui["error"],
        "charts.yellow": ui["warning"],
        "chat.editedFileForeground": ui["warning"],
        "chat.inputWorkingBorderColor1": ui["accent"],
        "chat.requestBubbleBackground": ui["surface_container"],
        "chat.requestBubbleHoverBackground": ui["surface_high"],
        "chat.slashCommandBackground": ui["accent_container"],
        "chat.slashCommandForeground": ui["on_accent_container"],
        "chat.thinkingShimmer": ui["on_surface_variant"],
        "checkbox.background": ui["surface_container"],
        "checkbox.border": ui["outline"],
        "checkbox.foreground": ui["on_surface"],
        "commandCenter.activeBackground": ui["surface_high"],
        "commandCenter.activeBorder": ui["outline_variant"],
        "commandCenter.activeForeground": ui["on_surface"],
        "commandCenter.background": ui["surface_low"],
        "commandCenter.border": ui["outline_variant"],
        "commandCenter.foreground": ui["on_surface"],
        "confetti.color1": ui["error"],
        "confetti.color2": _mix(ui["warning"], ui["error"], 0.5),
        "confetti.color3": ui["warning"],
        "confetti.color4": ui["success"],
        "confetti.color5": ui["link"],
        "confetti.color6": ui["secondary"],
        "diffEditor.unchangedRegionBackground": ui["surface_low"],
        "dropdown.listBackground": ui["surface_container"],
        "editor.findMatchBorder": ui["accent"],
        "editor.placeholder.foreground": ui["on_surface_variant"],
        "editor.rangeHighlightBackground": _alpha(ui["accent"], "1a"),
        "editorCodeLens.foreground": ui["on_surface_variant"],
        "editorCommentsWidget.rangeActiveBackground": _alpha(ui["accent"], "33"),
        "editorCommentsWidget.rangeBackground": _alpha(ui["accent"], "1a"),
        "editorGroupHeader.connectedTabsBackground": ui["surface_container"],
        "editorOverviewRuler.addedForeground": ui["success"],
        "editorOverviewRuler.deletedForeground": ui["error"],
        "editorOverviewRuler.errorForeground": ui["error"],
        "editorOverviewRuler.findMatchForeground": ui["accent"],
        "editorOverviewRuler.modifiedForeground": ui["warning"],
        "editorOverviewRuler.warningForeground": ui["warning"],
        "editorStickyScroll.background": ui["surface_low"],
        "editorStickyScroll.border": ui["outline_variant"],
        "editorStickyScroll.shadow": _alpha(ui["surface_lowest"], "00"),
        "editorStickyScrollHover.background": ui["surface_container"],
        "editorSuggestWidget.focusOutline": ui["border_focus"],
        "editorSuggestWidget.selectedForeground": ui["on_surface"],
        "editorSuggestWidget.selectedIconForeground": ui["accent"],
        "extensionButton.prominentBackground": ui["accent"],
        "extensionButton.prominentForeground": ui["on_accent"],
        "extensionButton.prominentHoverBackground": accent_hover,
        "inlineChat.border": _alpha(ui["outline_variant"], "00"),
        "inputValidation.errorForeground": ui["error"],
        "inputValidation.infoForeground": ui["link"],
        "inputValidation.warningForeground": ui["warning"],
        "keybindingLabel.foreground": ui["on_surface"],
        "list.activeSelectionIconForeground": ui["on_surface"],
        "list.focusAndSelectionOutline": ui["accent"],
        "list.invalidItemForeground": ui["error"],
        "menu.selectionBorder": ui["accent"],
        "minimapSlider.background": _alpha(ui["outline"], "33"),
        "minimapSlider.hoverBackground": _alpha(ui["outline"], "55"),
        "minimapSlider.activeBackground": _alpha(ui["outline"], "77"),
        "modernActivityBar.border": ui["outline_variant"],
        "modernActivityBarItem.activeBackground": ui["surface_high"],
        "modernActivityBarItem.activeForeground": ui["on_surface"],
        "modernActivityBarItem.hoverBackground": ui["surface_container"],
        "modernActivityBarItem.hoverForeground": ui["on_surface"],
        "notebook.cellBorderColor": ui["outline_variant"],
        "notebook.selectedCellBackground": _alpha(ui["accent"], "26"),
        "notificationLink.foreground": ui["link"],
        "notificationToast.border": ui["outline_variant"],
        "panelSectionHeader.border": ui["outline_variant"],
        "panelStickyScroll.shadow": _alpha(ui["surface_lowest"], "00"),
        "ports.iconRunningProcessForeground": ui["success"],
        "quickInputList.focusHighlightForeground": ui["on_surface"],
        "quickInputList.focusIconForeground": ui["on_surface"],
        "searchEditor.textInputBorder": ui["outline_variant"],
        "settings.dropdownBackground": ui["surface_container"],
        "settings.dropdownBorder": ui["outline_variant"],
        "settings.headerForeground": ui["on_surface"],
        "settings.modifiedItemIndicator": ui["accent"],
        "settings.numberInputBorder": ui["outline_variant"],
        "settings.textInputBorder": ui["outline_variant"],
        "sideBarStickyScroll.shadow": _alpha(ui["surface_lowest"], "00"),
        "statusBar.focusBorder": ui["accent"],
        "statusBar.inactiveBackground": ui["surface_low"],
        "statusBar.noFolderForeground": ui["on_surface_variant"],
        "statusBarItem.compactHoverBackground": ui["surface_high"],
        "statusBarItem.errorBackground": ui["error"],
        "statusBarItem.errorHoverBackground": _mix(ui["error"], ui["on_error"], 0.12),
        "statusBarItem.focusBorder": ui["accent"],
        "statusBarItem.hoverForeground": ui["on_surface"],
        "statusBarItem.prominentBackground": _alpha(ui["on_surface_variant"], "66"),
        "statusBarItem.prominentForeground": ui["on_surface"],
        "statusBarItem.prominentHoverBackground": _alpha(ui["on_surface_variant"], "99"),
        "statusBarItem.prominentHoverForeground": ui["on_surface"],
        "statusBarItem.remoteHoverBackground": accent_hover,
        "statusBarItem.remoteHoverForeground": ui["on_accent"],
        "surface.background": ui["surface"],
        "surface.border": ui["outline_variant"],
        "surface.foreground": ui["on_surface"],
        "tab.activeBorder": ui["surface"],
        "tab.divider": ui["outline_variant"],
        "tab.hoverForeground": ui["on_surface"],
        "tab.selectedBackground": ui["surface_high"],
        "tab.selectedBorderTop": ui["accent"],
        "tab.selectedForeground": ui["on_surface"],
        "tab.unfocusedActiveBackground": ui["surface"],
        "tab.unfocusedActiveBorder": ui["surface"],
        "tab.unfocusedHoverBackground": ui["surface_container"],
        "tab.unfocusedInactiveBackground": ui["surface_low"],
        "tab.unfocusedInactiveForeground": ui["on_surface_variant"],
        "terminal.tab.activeBorder": ui["accent"],
        "textCodeBlock.background": ui["surface_low"],
        "textPreformat.background": ui["surface_container"],
        "textSeparator.foreground": ui["outline_variant"],
        "toolbar.activeBackground": ui["surface_high"],
        "toolbar.hoverBackground": ui["surface_container"],
        "welcomePage.progress.foreground": ui["accent"],
        "widget.border": ui["outline_variant"],
    }
    for token, key in (
        ("black", "terminal.ansiBlack"),
        ("red", "terminal.ansiRed"),
        ("green", "terminal.ansiGreen"),
        ("yellow", "terminal.ansiYellow"),
        ("blue", "terminal.ansiBlue"),
        ("magenta", "terminal.ansiMagenta"),
        ("cyan", "terminal.ansiCyan"),
        ("white", "terminal.ansiWhite"),
        ("bright_black", "terminal.ansiBrightBlack"),
        ("bright_red", "terminal.ansiBrightRed"),
        ("bright_green", "terminal.ansiBrightGreen"),
        ("bright_yellow", "terminal.ansiBrightYellow"),
        ("bright_blue", "terminal.ansiBrightBlue"),
        ("bright_magenta", "terminal.ansiBrightMagenta"),
        ("bright_cyan", "terminal.ansiBrightCyan"),
        ("bright_white", "terminal.ansiBrightWhite"),
    ):
        colors_map[key] = terminal[token]
    return colors_map


def _token_colors(theme: ModeTheme) -> list[dict[str, Any]]:
    syntax = theme.syntax
    groups: tuple[tuple[str, tuple[str, ...], str, str | None], ...] = (
        (
            "Comments",
            ("comment", "comment.block", "comment.line", "punctuation.definition.comment"),
            "comment",
            "italic",
        ),
        ("Keywords", ("keyword", "keyword.control", "keyword.other"), "keyword", None),
        ("Storage", ("storage", "storage.type", "storage.modifier"), "storage", None),
        (
            "Strings",
            ("string", "string.quoted", "string.template", "string.unquoted"),
            "string",
            None,
        ),
        (
            "String escapes",
            ("constant.character.escape", "string.regexp"),
            "escape",
            None,
        ),
        ("Numbers", ("constant.numeric",), "number", None),
        (
            "Constants",
            (
                "constant",
                "constant.language",
                "constant.character",
                "constant.other",
                "variable.other.constant",
            ),
            "constant",
            None,
        ),
        (
            "Functions",
            ("entity.name.function", "support.function", "meta.function-call"),
            "function",
            None,
        ),
        (
            "Types",
            (
                "entity.name.type",
                "entity.name.class",
                "entity.other.inherited-class",
                "support.type",
                "support.class",
            ),
            "type",
            None,
        ),
        (
            "Variables",
            ("variable", "variable.other", "meta.definition.variable"),
            "variable",
            None,
        ),
        ("Parameters", ("variable.parameter",), "parameter", None),
        (
            "Properties",
            (
                "variable.other.property",
                "variable.other.member",
                "support.type.property-name",
            ),
            "property",
            None,
        ),
        (
            "Operators",
            (
                "keyword.operator",
                "keyword.operator.assignment",
                "keyword.operator.arithmetic",
            ),
            "operator",
            None,
        ),
        (
            "Punctuation",
            (
                "punctuation",
                "meta.brace",
                "punctuation.separator",
                "punctuation.terminator",
            ),
            "punctuation",
            None,
        ),
        ("Tags", ("entity.name.tag",), "tag", None),
        ("Attributes", ("entity.other.attribute-name",), "attribute", None),
        ("Headings", ("markup.heading", "entity.name.section"), "heading", "bold"),
        (
            "Links",
            ("markup.underline.link", "string.other.link"),
            "link",
            "underline",
        ),
        ("Invalid", ("invalid", "invalid.illegal"), "invalid", None),
        (
            "Inserted",
            ("markup.inserted", "meta.diff.header.to-file"),
            "added",
            None,
        ),
        (
            "Deleted",
            ("markup.deleted", "meta.diff.header.from-file"),
            "deleted",
            None,
        ),
        ("Modified", ("markup.changed",), "modified", None),
    )
    result: list[dict[str, Any]] = []
    for name, scopes, token, font_style in groups:
        settings: dict[str, str] = {"foreground": syntax[token]}
        if font_style:
            settings["fontStyle"] = font_style
        result.append({"name": name, "scope": list(scopes), "settings": settings})
    return result


def theme_name(mode: str) -> str:
    return DARK_THEME if mode == "dark" else LIGHT_THEME


def render_theme(document: ThemeDocument, mode: str) -> str:
    if mode not in ("light", "dark"):
        raise ValueError(f"Unknown mode {mode!r}")
    theme = document.mode(mode)
    payload = {
        "$schema": "vscode://schemas/color-theme",
        "name": theme_name(mode),
        "type": mode,
        "colors": _ui_colors(theme),
        "tokenColors": _token_colors(theme),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_package() -> str:
    payload = {
        "name": THEME_EXTENSION_NAME,
        "displayName": "Monet Theme",
        "description": "Material You light and dark themes generated by Monet GNOME",
        "version": THEME_VERSION,
        "publisher": THEME_PUBLISHER,
        "engines": {"vscode": "^1.70.0"},
        "categories": ["Themes"],
        "contributes": {
            "themes": [
                {
                    "label": DARK_THEME,
                    "uiTheme": "vs-dark",
                    "path": "./themes/monet-dark.json",
                },
                {
                    "label": LIGHT_THEME,
                    "uiTheme": "vs",
                    "path": "./themes/monet-light.json",
                },
            ]
        },
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _extension_files(target: Target, document: ThemeDocument) -> list[tuple[Path, str]]:
    root = target.extensions / THEME_DIR_NAME
    return [
        (root / "package.json", render_package()),
        (root / "themes" / "monet-dark.json", render_theme(document, "dark")),
        (root / "themes" / "monet-light.json", render_theme(document, "light")),
    ]


# ---------------------------------------------------------------------------
# Apply and reset


def _vscode_running() -> bool:
    proc = Path("/proc")
    if not proc.is_dir():
        return False
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            continue
        if comm == "code":
            return True
    return False


def _legacy_extension_dirs(extensions_dir: Path) -> list[Path]:
    if not extensions_dir.is_dir():
        return []
    return sorted(
        path
        for path in extensions_dir.iterdir()
        if path.is_dir() and path.name.startswith(LEGACY_THEME_DIR_PREFIX)
    )


def _remove_legacy_extension_dirs(target: Target, state: State) -> None:
    """Delete the previous publisher's generated folder and state records."""
    changed = False
    legacy_marker = f"/{LEGACY_THEME_DIR_PREFIX}"
    for key in list(state.data.get("files", {})):
        if legacy_marker in key:
            state.data["files"].pop(key, None)
            changed = True
    for legacy in _legacy_extension_dirs(target.extensions):
        shutil.rmtree(legacy, ignore_errors=True)
    if changed:
        state.save()


def _is_ours(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    identifier = str((entry.get("identifier") or {}).get("id", "")).lower()
    relative = str(entry.get("relativeLocation", ""))
    return identifier in _OUR_EXTENSION_IDS or relative.startswith(
        LEGACY_THEME_DIR_PREFIX
    )


def _register_extension(target: Target, state: State) -> None:
    """Make VS Code's scanner accept the directly-written extension folder.

    VS Code only loads extensions listed in ``extensions.json``; a folder
    it does not know is marked in ``.obsolete`` as removed and ignored
    forever after (which also makes it silently drop our
    ``workbench.colorTheme`` setting).  Register the entry, migrate the old
    publisher's folder/entry, and clear any stale ``.obsolete`` marker for
    our folders.
    """
    extensions_dir = target.extensions
    registry = extensions_dir / "extensions.json"
    obsolete = extensions_dir / ".obsolete"
    _remove_legacy_extension_dirs(target, state)
    state.backup_file(registry)
    state.backup_file(obsolete)

    try:
        obsolete_data = json.loads(read_text(obsolete) or "{}")
    except (ValueError, json.JSONDecodeError):
        obsolete_data = {}
    if isinstance(obsolete_data, dict):
        obsolete_changed = THEME_DIR_NAME in obsolete_data
        obsolete_data.pop(THEME_DIR_NAME, None)
        for name in list(obsolete_data):
            if name.startswith(LEGACY_THEME_DIR_PREFIX):
                obsolete_data.pop(name)
                obsolete_changed = True
        if obsolete_changed:
            atomic_write(obsolete, json.dumps(obsolete_data), mode=0o644)

    try:
        entries = json.loads(read_text(registry) or "[]")
    except (ValueError, json.JSONDecodeError):
        entries = []
    if not isinstance(entries, list):
        entries = []

    new_id = THEME_EXTENSION_ID.lower()
    existing = next(
        (
            entry
            for entry in entries
            if isinstance(entry, dict)
            and str((entry.get("identifier") or {}).get("id", "")).lower()
            == new_id
        ),
        None,
    )
    entries = [entry for entry in entries if not _is_ours(entry)]
    folder = extensions_dir / THEME_DIR_NAME
    try:
        size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
    except OSError:
        size = 0
    existing_uuid = None
    metadata = None
    if isinstance(existing, dict):
        existing_uuid = (existing.get("identifier") or {}).get("uuid")
        if isinstance(existing.get("metadata"), dict):
            metadata = existing["metadata"]
    location = str(folder)
    entries.append(
        {
            "identifier": {
                "id": THEME_EXTENSION_ID,
                "uuid": existing_uuid
                or str(uuid.uuid5(uuid.NAMESPACE_URL, THEME_EXTENSION_ID)),
            },
            "version": THEME_VERSION,
            "name": THEME_EXTENSION_NAME,
            "publisher": THEME_PUBLISHER,
            "targetPlatform": "undefined",
            "relativeLocation": THEME_DIR_NAME,
            "location": {
                "$mid": 1,
                "fsPath": location,
                "_sep": 1,
                "path": location,
                "scheme": "file",
            },
            "metadata": metadata
            or {
                "installedTimestamp": int(time.time() * 1000),
                "targetPlatform": "undefined",
                "size": size,
            },
        }
    )
    atomic_write(registry, json.dumps(entries) + "\n", mode=0o644)


def _unregister_extension(target: Target, state: State) -> None:
    extensions_dir = target.extensions
    registry = extensions_dir / "extensions.json"
    try:
        entries = json.loads(read_text(registry) or "[]")
    except (ValueError, json.JSONDecodeError):
        entries = None
    if isinstance(entries, list):
        kept = [entry for entry in entries if not _is_ours(entry)]
        if len(kept) != len(entries):
            atomic_write(registry, json.dumps(kept) + "\n", mode=0o644)
    # The filtered registry stays as-is (other extensions may have been
    # registered since); only the .obsolete marker is restored.
    state.data.get("files", {}).pop(str(registry), None)
    state.restore_file(extensions_dir / ".obsolete")


def _settings_record(parsed: dict[str, Any], settings_existed: bool) -> dict[str, Any]:
    keys = (SETTINGS_THEME_KEY, SETTINGS_AUTODETECT_KEY)
    return {
        "present": {key: key in parsed for key in keys},
        "values": {key: parsed.get(key) for key in keys},
        "settings_existed": settings_existed,
    }


def apply(
    document: ThemeDocument,
    state: State,
    *,
    mode: str = "dark",
    dry_run: bool = False,
) -> tuple[str, list[str]]:
    warnings: list[str] = []
    found = targets()
    if not found:
        warnings.append("No VS Code installation found")
        detail = "Monet theme family"
        if dry_run:
            detail += " (dry run)"
        return detail, warnings

    selected = theme_name(mode)
    if not dry_run and _vscode_running():
        # A running instance only scans extensions at startup; without a
        # reload it cannot resolve the theme and may drop the setting.
        warnings.append("Restart VS Code to load the Monet theme")
    for target in found:
        settings = target.settings
        existing = read_text(settings) or ""
        parse_ok = True
        parsed: dict[str, Any] = {}
        if existing.strip():
            try:
                parsed_value = parse_jsonc(existing)
            except (ValueError, json.JSONDecodeError) as error:
                parse_ok = False
                warnings.append(f"Could not parse VS Code settings at {settings}: {error}")
            else:
                if isinstance(parsed_value, dict):
                    parsed = parsed_value
                else:
                    parse_ok = False
                    warnings.append(
                        f"VS Code settings at {settings} must contain a JSON object"
                    )

        if dry_run:
            if not parse_ok:
                warnings.append(
                    f"VS Code settings at {settings} would be left untouched; "
                    f"select {LIGHT_THEME} or {DARK_THEME} manually"
                )
            continue

        for path, content in _extension_files(target, document):
            state.backup_file(path)
            atomic_write(path, content, mode=0o644)
        _register_extension(target, state)

        if parse_ok:
            state.remember_original(
                f"{STATE_PREFIX}{settings}",
                _settings_record(parsed, settings.exists()),
            )
            updated = set_property(existing, SETTINGS_THEME_KEY, selected)
            updated = set_property(updated, SETTINGS_AUTODETECT_KEY, False)
            if not updated.endswith("\n"):
                updated += "\n"
            atomic_write(settings, updated)
        else:
            warnings.append(
                f"VS Code settings at {settings} was left untouched; "
                f"select {LIGHT_THEME} or {DARK_THEME} manually"
            )

    if not dry_run:
        state.save()
    detail = f"Monet light/dark themes · {len(found)} installation(s)"
    if dry_run:
        detail += " (dry run)"
    return detail, warnings


def _is_theme_dir(directory: Path) -> bool:
    return (
        directory.name in ("themes", THEME_DIR_NAME)
        or directory.name.startswith(LEGACY_THEME_DIR_PREFIX)
    )


def _prune_extension_dirs(path: Path) -> None:
    directory = path.parent
    while _is_theme_dir(directory):
        try:
            directory.rmdir()
        except OSError:
            break
        directory = directory.parent


def reset(state: State, *, dry_run: bool = False) -> tuple[str, list[str]]:
    record_keys = [
        key
        for key in state.data.get("original", {})
        if key.startswith(STATE_PREFIX)
    ]
    markers = (f"/{THEME_DIR_NAME}/", f"/{LEGACY_THEME_DIR_PREFIX}")
    file_keys = [
        key
        for key in state.data.get("files", {})
        if any(marker in key for marker in markers)
    ]
    if dry_run:
        if record_keys or file_keys:
            return "Would restore VS Code settings and remove the Monet theme", []
        return "Would remove the Monet theme", []

    warnings: list[str] = []
    for target in targets():
        _unregister_extension(target, state)
        _remove_legacy_extension_dirs(target, state)
    restored = 0
    for state_key in record_keys:
        settings = Path(state_key[len(STATE_PREFIX):])
        record = state.data["original"][state_key]
        existing = read_text(settings)
        if existing is None or not isinstance(record, dict):
            state.data["original"].pop(state_key, None)
            continue
        try:
            updated = existing
            present = record.get("present", {})
            values = record.get("values", {})
            for key in (SETTINGS_THEME_KEY, SETTINGS_AUTODETECT_KEY):
                if present.get(key):
                    updated = set_property(updated, key, values.get(key))
                else:
                    updated, _ = remove_property(updated, key)
            if record.get("settings_existed"):
                if updated and not updated.endswith("\n"):
                    updated += "\n"
                atomic_write(settings, updated)
            else:
                parsed = parse_jsonc(updated) if updated.strip() else {}
                if parsed is None or parsed == {}:
                    try:
                        settings.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    if not updated.endswith("\n"):
                        updated += "\n"
                    atomic_write(settings, updated)
            state.data["original"].pop(state_key, None)
            restored += 1
        except (ValueError, json.JSONDecodeError) as error:
            warnings.append(f"Could not restore VS Code settings at {settings}: {error}")

    state.save()
    for key in file_keys:
        path = Path(key)
        state.restore_file(path)
        _prune_extension_dirs(path)

    if warnings:
        return "Removed the Monet VS Code theme; settings need attention", warnings
    if restored:
        return "Restored VS Code settings and removed the Monet theme", warnings
    return "Removed the Monet VS Code theme", warnings


__all__ = [
    "DARK_THEME",
    "LEGACY_THEME_EXTENSION_ID",
    "LIGHT_THEME",
    "SETTINGS_AUTODETECT_KEY",
    "SETTINGS_THEME_KEY",
    "STATE_PREFIX",
    "THEME_DIR_NAME",
    "THEME_EXTENSION_ID",
    "THEME_VERSION",
    "Target",
    "apply",
    "available",
    "has_state",
    "render_package",
    "render_theme",
    "reset",
    "targets",
    "theme_name",
]
