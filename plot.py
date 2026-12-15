# Copyright 2026 Valentin Richter

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple


def import_plotting() -> tuple[Any, Any, Any]:
    try:
        import matplotlib.dates as mdates
        import matplotlib.pyplot as plt
        import numpy as np
    except Exception as exc:
        raise RuntimeError(
            "Matplotlib and numpy are required to generate the Gantt chart. "
            "Install them with `pip install matplotlib numpy`."
        ) from exc
    return mdates, plt, np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
POS_FILE = os.path.join(DATA_DIR, "positions.json")
TRACK_FILE = os.path.join(DATA_DIR, "tracking.json")
GANTT_PRICE_FILE = os.path.join(DATA_DIR, "gantt_price.png")
GANTT_EXPIRATION_FILE = os.path.join(DATA_DIR, "gantt_expiration.png")


def _format_money(v: Optional[float]) -> str:
    if v is None:
        return "N/A"
    try:
        rounded = round(float(v), 2)
        return f"${rounded:,.2f}"
    except Exception:
        return str(v)

FONT_FAMILY = "DejaVu Sans, Arial, sans-serif"
TABLE_FONT_SIZE = "13.5px"
TABLE_BORDER = "1px solid #2a2a2a"
TABLE_PADDING = "8px"
POSITIVE_COLOR = "#00ff00"
NEGATIVE_COLOR = "#ff0000"


def _is_gain(bar_color: str) -> bool:
    """Check if bar color represents a gain position."""
    return bar_color in ("lime", "green")


def _is_loss(bar_color: str) -> bool:
    """Check if bar color represents a loss position."""
    return bar_color in ("red",)


def _get_base_color(bar_color: str) -> str:
    """Get hex color from bar color name."""
    return POSITIVE_COLOR if _is_gain(bar_color) else NEGATIVE_COLOR if _is_loss(bar_color) else "#ffffff"


def _hex_to_rgba(hex_color: str, alpha: float) -> tuple[float, float, float, float]:
    """Convert hex color to RGBA tuple with given alpha."""
    try:
        h = hex_color.lstrip("#")
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
        return (r, g, b, max(0.0, min(1.0, alpha)))
    except Exception:
        return (1.0, 1.0, 1.0, alpha)


def _format_money_html(v: Optional[float]) -> str:
    if v is None:
        return "N/A"
    try:
        value = float(v)
    except Exception:
        return str(v)

    rounded = round(value, 2)
    # If the value rounds to zero at two decimal places, show as $0.00
    if rounded == 0.0:
        return f"${abs(rounded):,.2f}"
    if rounded < 0:
        return f"(${abs(rounded):,.2f})"
    return f"${rounded:,.2f}"


def _money_color(v: Optional[float]) -> str:
    if v is None:
        return "white"
    try:
        value = float(v)
    except Exception:
        return "white"
    rounded = round(value, 2)
    # Values that round to $0.00 should be neutral/white
    if rounded == 0.0:
        return "white"
    if value < 0:
        return NEGATIVE_COLOR
    return POSITIVE_COLOR


def _compute_option_values(option: Dict[str, Any], tracking_data: Dict[str, Any]) -> Dict[str, Optional[float]]:
    underlying = option.get("underlying")
    strike = option.get("strike")
    put_call = option.get("put_call")
    quantity = option.get("quantity")
    market_value = option.get("market_value")
    underlying_mark = None

    if underlying and isinstance(tracking_data, dict) and underlying in tracking_data:
        try:
            underlying_mark = tracking_data[underlying].get("mark")
        except Exception:
            underlying_mark = None

    intrinsic_per = None
    if isinstance(underlying_mark, (int, float)) and isinstance(strike, (int, float)):
        if isinstance(put_call, str) and put_call.upper().startswith("C"):
            intrinsic_per = max(0.0, underlying_mark - float(strike))
        elif isinstance(put_call, str) and put_call.upper().startswith("P"):
            intrinsic_per = max(0.0, float(strike) - underlying_mark)

    premium_per = None
    if isinstance(market_value, (int, float)) and isinstance(quantity, (int, float)) and quantity != 0:
        premium_per = abs(market_value) / abs(quantity)

    sign = 1 if isinstance(quantity, (int, float)) and quantity >= 0 else -1
    intrinsic_total = None
    extrinsic_total = None
    if intrinsic_per is not None and isinstance(quantity, (int, float)):
        intrinsic_total = sign * intrinsic_per * abs(quantity)
    if intrinsic_per is not None and premium_per is not None and isinstance(quantity, (int, float)):
        extrinsic_total = sign * (premium_per - intrinsic_per) * abs(quantity)

    return {
        "intrinsic": intrinsic_total,
        "extrinsic": extrinsic_total,
    }


def _expiration_sort_key(option: Dict[str, Any]) -> Tuple[datetime.datetime, float, str]:
    for key in ("market_value", "option_price", "cost_basis"):
        value = option.get(key)
        if isinstance(value, (int, float)) and float(value) != 0.0:
            price_value = abs(float(value))
            break
    else:
        price_value = 0.0

    return (
        option.get("expiration") or datetime.datetime.min,
        -price_value,
        option.get("label") or "",
    )


def _price_sort_key(option: Dict[str, Any]) -> Tuple[float, float, str]:
    quantity = option.get("quantity")
    signed_quantity = float(quantity) if isinstance(quantity, (int, float)) else 0.0
    price = option.get("market_value")
    try:
        price_value = float(price)
    except Exception:
        price_value = float(option.get("option_price") or 0.0)
    return (-price_value, -signed_quantity, option.get("label") or "")


def _collect_option_rows(positions_data: Dict[str, Any], tracking_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    all_options: List[Dict[str, Any]] = []

    for entry in positions_data.get("summary", []):
        if not isinstance(entry, dict):
            continue

        instrument = entry.get("instrument") or {}
        symbol = entry.get("symbol") or instrument.get("symbol")
        underlying = instrument.get("underlyingSymbol") or entry.get("underlying_symbol") or "UNKNOWN"
        strike = entry.get("strike_price")
        if not isinstance(strike, (int, float)):
            strike = next(
                (instrument.get(key) for key in ("strikePrice", "strike", "exercisePrice")
                 if isinstance(instrument.get(key), (int, float))),
                None,
            )
        if not isinstance(strike, (int, float)) and isinstance(symbol, str):
            symbol_match = re.search(r"(\d{6})[CP]([0-9]{8})$", symbol.replace(" ", ""))
            if symbol_match:
                strike = int(symbol_match.group(2)) / 1000
        put_call = (instrument.get("putCall") or entry.get("type") or "").upper()
        init_date = entry.get("init")
        expiration_date = entry.get("expiration_date")

        if not init_date or not expiration_date:
            continue

        try:
            start = parse_date(init_date)
            end = parse_date(expiration_date)
        except ValueError:
            continue

        duration = end - start
        if duration.total_seconds() <= 0:
            continue

        market_value = lookup_market_value(tracking_data, symbol) if symbol else None
        quantity = entry.get("quantity")
        if not isinstance(quantity, (int, float)):
            quantity = 0.0

        option_price = None
        if isinstance(market_value, (int, float)) and quantity != 0:
            try:
                option_price = abs(market_value) / abs(quantity)
            except Exception:
                option_price = market_value
        else:
            option_price = market_value if isinstance(market_value, (int, float)) else 0.0

        cost_basis = entry.get("cost_basis")
        bar_color = "lime" if isinstance(cost_basis, (int, float)) and isinstance(market_value, (int, float)) and market_value > cost_basis else "red"

        label_parts = [underlying, str(strike) if strike is not None else "", put_call]
        label = " ".join(part for part in label_parts if part).strip()
        if not label:
            label = symbol or "option"

        all_options.append({
            "label": label,
            "symbol": symbol,
            "start": start,
            "expiration": end,
            "duration": duration,
            "bar_color": bar_color,
            "cost_basis": cost_basis,
            "label_color": "green" if put_call == "CALL" else "red" if put_call == "PUT" else "white",
            "market_value": market_value if isinstance(market_value, (int, float)) else 0.0,
            "option_price": option_price,
            "quantity": quantity,
            "strike": strike,
            "put_call": put_call,
            "underlying": underlying,
        })

    return all_options


def _ordered_option_groups(
    positions_data: Dict[str, Any],
    tracking_data: Dict[str, Any],
    sort_mode: str = "market_value",
) -> List[Tuple[str, List[Dict[str, Any]]]]:
    all_options = _collect_option_rows(positions_data, tracking_data)
    if sort_mode == "expiration":
        sorted_options = sorted(all_options, key=_expiration_sort_key)
        return [("__all__", sorted_options)]

    grouped_options: Dict[str, List[Dict[str, Any]]] = {}
    for option in all_options:
        grouped_options.setdefault(option["underlying"], []).append(option)

    for option_list in grouped_options.values():
        option_list.sort(key=_price_sort_key)

    return sorted(
        grouped_options.items(),
        key=lambda item: sum(opt.get("market_value", 0.0) for opt in item[1]),
        reverse=True,
    )


def _ordered_options_for_chart(
    positions_data: Dict[str, Any],
    tracking_data: Dict[str, Any],
    sort_mode: str = "market_value",
) -> List[Dict[str, Any]]:
    ordered_groups = _ordered_option_groups(positions_data, tracking_data, sort_mode=sort_mode)
    return [option for _, options in ordered_groups for option in options]


def _build_values_table_html(groups: List[Tuple[str, List[Dict[str, Any]]]]) -> str:
    html = [
        "<div style='width:100%; overflow-x:auto;'>",
        f"<table class='watchlist-table values-table' style='font-family:{FONT_FAMILY}; color:white;'>",
        "<thead>",
        "<tr>",
        "<th style='text-align:left; white-space:nowrap;'>Underlying</th>",
        "<th style='text-align:left; white-space:nowrap;'>Position</th>",
        "<th style='text-align:right; white-space:nowrap;'>Qty</th>",
        "<th style='text-align:right; white-space:nowrap;'>Intrinsic</th>",
        "<th style='text-align:right; white-space:nowrap;'>Extrinsic</th>",
        "</tr>",
        "</thead>",
        "<tbody>",
    ]
    tracking = load_tracking()

    for underlying, options in groups:
        if underlying == "__all__":
            for option in options:
                values = _compute_option_values(option, tracking)
                intrinsic = values["intrinsic"]
                extrinsic = values["extrinsic"]
                intrinsic_html = _format_money_html(intrinsic)
                extrinsic_html = _format_money_html(extrinsic)
                intrinsic_color = _money_color(intrinsic)
                extrinsic_color = _money_color(extrinsic)
                html.append(
                    "<tr>"
                    "<td style='white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>%s</td>"
                    "<td style='white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>%s</td>"
                    "<td style='text-align:right;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "</tr>" % (
                        option.get("underlying", ""),
                        option["label"],
                        option["quantity"],
                        intrinsic_color,
                        intrinsic_html,
                        extrinsic_color,
                        extrinsic_html,
                    )
                )
            continue

        n = len(options)
        # representative mark: use tracking mark for the underlying if available
        rep_mark = None
        try:
            entry = tracking.get(underlying) if isinstance(tracking, dict) else None
            if isinstance(entry, dict):
                rep_mark = entry.get("mark")
        except Exception:
            rep_mark = None

        underlying_label = underlying
        if rep_mark is not None:
            try:
                underlying_label = f"{underlying} {float(rep_mark):,.2f}"
            except Exception:
                underlying_label = f"{underlying} {rep_mark}"

        for idx, option in enumerate(options):
            values = _compute_option_values(option, tracking)
            intrinsic = values["intrinsic"]
            extrinsic = values["extrinsic"]
            intrinsic_html = _format_money_html(intrinsic)
            extrinsic_html = _format_money_html(extrinsic)
            intrinsic_color = _money_color(intrinsic)
            extrinsic_color = _money_color(extrinsic)
            if idx == 0:
                # Render underlying cell with rowspan equal to number of options
                # Position cell: prevent wrapping so PUT/CALL stays on same line
                html.append(
                    "<tr>"
                    "<td rowspan='%d' style='font-weight:bold; background:#262626; vertical-align:middle; white-space:nowrap;'>%s</td>"
                    "<td style='white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>%s</td>"
                    "<td style='text-align:right;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "</tr>" % (
                        n,
                        underlying_label,
                        option["label"],
                        option["quantity"],
                        intrinsic_color,
                        intrinsic_html,
                        extrinsic_color,
                        extrinsic_html,
                    )
                )
            else:
                html.append(
                    "<tr>"
                    "<td style='white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>%s</td>"
                    "<td style='text-align:right;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "<td style='text-align:right; color:%s;'>%s</td>"
                    "</tr>" % (
                        option["label"],
                        option["quantity"],
                        intrinsic_color,
                        intrinsic_html,
                        extrinsic_color,
                        extrinsic_html,
                    )
                )
    html.append("</tbody></table></div>")
    return "".join(html)


def parse_date(value: Any) -> datetime.datetime:
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, datetime.date):
        return datetime.datetime(value.year, value.month, value.day)
    if not value:
        raise ValueError("Missing date value")

    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%m/%d/%Y", "%m/%d/%y"):
            try:
                return datetime.datetime.strptime(value, fmt)
            except ValueError:
                continue
    raise ValueError(f"Unrecognized date format: {value}")


def load_positions() -> Dict[str, Any]:
    if not os.path.exists(POS_FILE):
        raise FileNotFoundError(f"Position file not found: {POS_FILE}. Run data.py first.")
    with open(POS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def load_tracking() -> Dict[str, Any]:
    if not os.path.exists(TRACK_FILE):
        return {}
    with open(TRACK_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def lookup_market_value(tracking_data: Dict[str, Any], symbol: str) -> Optional[float]:
    if not isinstance(tracking_data, dict):
        return None
    for entry in tracking_data.values():
        if not isinstance(entry, dict):
            continue
        options = entry.get("options")
        if isinstance(options, dict) and symbol in options:
            value = options[symbol].get("market_value")
            if isinstance(value, (int, float)):
                return value
    top_entry = tracking_data.get(symbol)
    if isinstance(top_entry, dict):
        value = top_entry.get("market_value")
        if isinstance(value, (int, float)):
            return value
    return None




def _resolve_output_file(sort_mode: str, output_file: Optional[str] = None) -> str:
    if output_file:
        return output_file
    return GANTT_EXPIRATION_FILE if sort_mode == "expiration" else GANTT_PRICE_FILE


def make_gantt_chart(sort_mode: str = "market_value", output_file: Optional[str] = None) -> None:
    if not os.path.exists(POS_FILE):
        print(f"No positions file found at {POS_FILE}; skipping Gantt chart.")
        return

    output_path = _resolve_output_file(sort_mode=sort_mode, output_file=output_file)

    positions_data = load_positions()
    tracking_data = load_tracking()

    ordered_options = _ordered_options_for_chart(positions_data, tracking_data, sort_mode=sort_mode)
    if not ordered_options:
        print("No valid option positions found for Gantt chart.")
        return

    # First pass: collect all options with raw alpha values
    option_data: List[Dict[str, Any]] = []
    for option in ordered_options:
            market_value = option.get("market_value")
            cost_basis = option.get("cost_basis")
            quantity = option.get("quantity")
            raw_alpha = 1.0
            bar_color = option.get("bar_color")
            
            try:
                if isinstance(market_value, (int, float)) and isinstance(cost_basis, (int, float)) and cost_basis != 0:
                    if isinstance(quantity, (int, float)) and quantity > 0:
                        # Long position: raw alpha based on % deviation from cost basis
                        pct_change = abs((market_value - cost_basis) / cost_basis)
                        raw_alpha = 0.2 + 0.8 * min(1.0, pct_change)
                    else:
                        # Short position: raw alpha based on market_value/cost_basis
                        ratio = market_value / cost_basis
                        raw_alpha = 1.0 - min(1.0, ratio)
            except Exception:
                raw_alpha = 1.0
            
            option_data.append({
                "option": option,
                "raw_alpha": raw_alpha,
                "bar_color": bar_color,
                "market_value": market_value,
                "cost_basis": cost_basis,
            })

    # Separate into gain (green) and loss (red) groups, find max alpha in each
    gain_alphas = [d["raw_alpha"] for d in option_data if _is_gain(d["bar_color"])]
    loss_alphas = [d["raw_alpha"] for d in option_data if _is_loss(d["bar_color"])]
    
    max_gain_alpha = max(gain_alphas) if gain_alphas else 1.0
    max_loss_alpha = max(loss_alphas) if loss_alphas else 1.0

    # Second pass: render with normalized alphas
    rows: List[str] = []
    starts: List[datetime.datetime] = []
    durations: List[datetime.timedelta] = []
    colors: List[Any] = []
    outline_colors: List[Optional[str]] = []
    label_colors: List[str] = []
    expiration_labels: List[str] = []

    for data in option_data:
        option = data["option"]
        raw_alpha = data["raw_alpha"]
        bar_color = data["bar_color"]
        market_value = data["market_value"]
        cost_basis = data["cost_basis"]
        
        rows.append(option["label"])
        starts.append(option["start"])
        durations.append(option["duration"])
        
        # Normalize alpha based on group (gain vs loss)
        if _is_gain(bar_color):
            alpha = (raw_alpha / max_gain_alpha) if max_gain_alpha > 0 else 1.0
        else:
            alpha = (raw_alpha / max_loss_alpha) if max_loss_alpha > 0 else 1.0
        
        # Determine outline color
        outline_color = None
        try:
            if isinstance(cost_basis, (int, float)) and isinstance(market_value, (int, float)):
                outline_color = "white" if cost_basis == market_value else _get_base_color(bar_color)
        except Exception:
            outline_color = None
        
        # Convert base color to RGBA
        base_hex = _get_base_color(bar_color)
        colors.append(_hex_to_rgba(base_hex, alpha))
        outline_colors.append(outline_color)
        label_colors.append(option["label_color"])
        expiration_labels.append((option["start"] + option["duration"]).strftime("%m/%d/%Y"))

    try:
        mdates, plt, np = import_plotting()
    except RuntimeError as exc:
        print(exc)
        return

    fig, ax = plt.subplots(figsize=(22.5, max(6, len(rows) * 0.6)), dpi=160)
    fig.patch.set_facecolor("#1e1e1e")
    ax.set_facecolor("#252525")
    plt.rcParams["font.family"] = "DejaVu Sans"

    y_positions = np.arange(len(rows))[::-1] * 13

    for i in range(len(rows)):
        ax.broken_barh(
            [(mdates.date2num(starts[i]), durations[i].days)],
            (y_positions[i] - 3, 6),
            facecolors=colors[i],
        )

    # Draw right-edge outlines for transparent bars
    for i in range(len(rows)):
        if outline_colors[i] is not None:
            x_right = mdates.date2num(starts[i]) + durations[i].days
            ax.plot(
                [x_right, x_right],
                [y_positions[i] - 3, y_positions[i] + 3],
                color=outline_colors[i],
                linewidth=1.5,
                solid_capstyle="butt",
            )

    # intrinsic/extrinsic labels are intentionally omitted from the Gantt chart

    ax.set_yticks(y_positions)
    ax.set_yticklabels(rows)
    for tick, color in zip(ax.get_yticklabels(), label_colors):
        tick.set_color(color)
        try:
            tick.set_fontsize(10)
        except Exception:
            pass

    x_max = max(mdates.date2num(starts[i] + durations[i]) for i in range(len(rows))) if rows else None
    if x_max is not None:
        current_xlim = ax.get_xlim()
        right_margin = max(2.5, (x_max - current_xlim[0]) * 0.04)
        ax.set_xlim(current_xlim[0], max(current_xlim[1], x_max + right_margin + 1.5))
        label_x = x_max + right_margin + 10.0
        for i, exp_label in enumerate(expiration_labels):
            ax.text(
                label_x,
                y_positions[i],
                exp_label,
                color="white",
                ha="left",
                va="center",
                fontsize=9,
            )

    generated_date = datetime.datetime.now().date()
    ax.axvline(
        mdates.date2num(generated_date),
        color="white",
        linewidth=1.0,
        alpha=0.9,
        zorder=5,
    )

    ax.xaxis_date()
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    fig.autofmt_xdate(rotation=45)

    ax.tick_params(colors="white", which="both", labelsize=10)
    for spine in ax.spines.values():
        spine.set_color("white")

    ax.set_title("Option position Gantt chart", color="white", fontsize=14)

    plt.tight_layout()
    os.makedirs(DATA_DIR, exist_ok=True)
    fig.savefig(output_path, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    make_gantt_chart()


def streamlit_dashboard() -> None:
    try:
        import streamlit as st
    except Exception as exc:
        raise RuntimeError("Streamlit is required for the dashboard. Install with `pip install streamlit`.") from exc

    st.set_page_config(page_title="Options Dashboard", layout="wide")
    st.markdown(
        f"""
        <style>
        body, .stApp, .block-container {{ background-color: #1e1e1e; color: white; font-family: {FONT_FAMILY}; }}
        .stApp .css-1d391kg, .stApp .css-1d391kg * {{ color: white; }}
        .stButton>button {{ background-color: #333333; color: white; }}
        table.watchlist-table {{ border-collapse:collapse; width:max-content; table-layout:auto; font-size:{TABLE_FONT_SIZE}; }}
        table.watchlist-table th, table.watchlist-table td {{ padding:{TABLE_PADDING}; border:{TABLE_BORDER}; }}
        table.watchlist-table th {{ background:#121212; color:white; }}
        table.watchlist-table tr {{ line-height:1.15; }}
        table.watchlist-table th, table.watchlist-table td {{ white-space:nowrap; }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.title("Options Dashboard")

    if "sort_mode" not in st.session_state:
        st.session_state.sort_mode = "market_value"

    def toggle_sort_mode() -> None:
        if st.session_state.sort_mode == "market_value":
            st.session_state.sort_mode = "expiration"
        else:
            st.session_state.sort_mode = "market_value"

    chart_output = _resolve_output_file(st.session_state.sort_mode)

    # Ensure chart exists (generate if needed)
    try:
        make_gantt_chart(sort_mode=st.session_state.sort_mode, output_file=chart_output)
    except Exception:
        pass

    if os.path.exists(chart_output):
        st.image(chart_output, use_container_width=False)
    else:
        st.info(f"No Gantt chart available. Run the position update to generate `{os.path.basename(chart_output)}`.")

    st.button(
        "Sort by Expiration" if st.session_state.sort_mode == "market_value" else "Sort by Price",
        on_click=toggle_sort_mode,
        use_container_width=True,
        type="primary",
    )

    positions = []
    ordered_options = []
    try:
        positions_data = load_positions()
        tracking_data = load_tracking()
        positions = _ordered_option_groups(positions_data, tracking_data)
    except Exception:
        positions = []

    if positions:
        positions = _ordered_option_groups(positions_data, tracking_data, sort_mode=st.session_state.sort_mode)
        ordered_options = _ordered_options_for_chart(positions_data, tracking_data, sort_mode=st.session_state.sort_mode)
        values_col, watchlist_col = st.columns([0.4, 0.6])
        with watchlist_col:
            st.markdown(_build_priority_table_html(ordered_options, tracking_data), unsafe_allow_html=True)
        with values_col:
            st.markdown(_build_values_table_html(positions), unsafe_allow_html=True)
    else:
        st.info("No position values available")


def _near_expiration_options(
    options: List[Dict[str, Any]],
    reference_date: Optional[datetime.date] = None,
    tracking_data: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    today = reference_date or datetime.datetime.now().date()
    two_weeks = today + datetime.timedelta(days=14)
    two_months = today + datetime.timedelta(days=60)
    priority: List[Dict[str, Any]] = []

    for option in options:
        expiration = option.get("expiration")
        if not isinstance(expiration, datetime.datetime):
            continue

        expiration_date = expiration.date()
        if not (today <= expiration_date <= two_months):
            continue

        if expiration_date <= two_weeks:
            priority.append(option)
            continue

        status, extrinsic_pct, _ = _priority_status(option, tracking_data or {})
        if status == "ITM" and extrinsic_pct is not None and extrinsic_pct < 10.0:
            priority.append(option)

    return priority


def _priority_status(
    option: Dict[str, Any], tracking_data: Dict[str, Any]
) -> Tuple[str, Optional[float], Optional[float]]:
    underlying = option.get("underlying")
    strike = option.get("strike")
    put_call = str(option.get("put_call") or "").upper()
    mark = None

    if underlying and isinstance(tracking_data, dict):
        entry = tracking_data.get(underlying)
        if isinstance(entry, dict):
            mark = entry.get("mark")

    if not isinstance(mark, (int, float)) or not isinstance(strike, (int, float)):
        return "N/A", None, None

    if put_call.startswith("C"):
        itm = float(mark) > float(strike)
        atm = float(mark) == float(strike)
    elif put_call.startswith("P"):
        itm = float(mark) < float(strike)
        atm = float(mark) == float(strike)
    else:
        return "N/A", None, None

    if not itm:
        if atm:
            return "ATM", None, None
        otm_pct = abs(float(strike) - float(mark)) / abs(float(mark)) * 100 if mark else None
        return "OTM", None, round(otm_pct, 1) if otm_pct is not None else None

    market_value = option.get("market_value")
    quantity = option.get("quantity")
    if isinstance(market_value, (int, float)) and isinstance(quantity, (int, float)) and quantity != 0:
        premium_per = abs(float(market_value)) / abs(float(quantity))
        intrinsic_per = float(mark) - float(strike) if put_call.startswith("C") else float(strike) - float(mark)
        extrinsic_per = max(0.0, premium_per - intrinsic_per)
        if premium_per > 0:
            return "ITM", round(min(100.0, extrinsic_per / premium_per * 100.0), 1), None

    return "ITM", None, None


def _build_priority_table_html(options: List[Dict[str, Any]], tracking_data: Dict[str, Any]) -> str:
    priority_options = _near_expiration_options(options, tracking_data=tracking_data)
    html = [
        "<div style='width:100%; overflow-x:auto;'>",
        f"<table class='watchlist-table values-table' style='font-family:{FONT_FAMILY}; color:white;'>",
        "<thead>",
        "<tr>",
        "<th style='text-align:left; white-space:nowrap;'>Underlying</th>",
        "<th style='text-align:left; white-space:nowrap;'>Position</th>",
        "<th style='text-align:left; white-space:nowrap;'>Exp</th>",
        "<th style='text-align:right; white-space:nowrap;'>Qty</th>",
        "<th style='text-align:center;'>Status</th>",
        "<th style='text-align:right;'>Extrinsic</th>",
        "<th style='text-align:right;'>OTM %</th>",
        "</tr></thead><tbody>",
    ]

    for option in priority_options:
        status, extrinsic_pct, otm_pct = _priority_status(option, tracking_data)
        status_color = "#00ff00" if status == "ITM" else "#ff0000" if status == "OTM" else "#ffffff"
        extrinsic_text = f"{extrinsic_pct:.1f}%" if extrinsic_pct is not None else "—"
        otm_text = f"{otm_pct:.1f}%" if otm_pct is not None else "—"
        html.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td style='text-align:right;'>%s</td>"
            "<td style='text-align:center;color:%s;font-weight:bold;'>%s</td>"
            "<td style='text-align:right;'>%s</td><td style='text-align:right;'>%s</td></tr>" % (
                option.get("underlying", ""),
                option.get("label", ""),
                option["expiration"].strftime("%m/%d/%Y"),
                option.get("quantity", ""),
                status_color,
                status,
                extrinsic_text,
                otm_text,
            )
        )

    html.append("</tbody></table></div>")
    if not priority_options:
        html.append("<p style='color:#bbbbbb;'>No positions meet the two-week or 90%-intrinsic watch criteria.</p>")
    return "".join(html)
