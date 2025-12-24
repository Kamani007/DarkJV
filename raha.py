import os, re, math
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from datetime import datetime
import matplotlib.lines as mlines
from scipy.stats import linregress
from pathlib import Path
from matplotlib.ticker import LogLocator, LogFormatterMathtext
 
# ── CONFIG ───────────────────────────────────────────────
light_base = Path(r"C:\Users\RahaKhosravi\SynologyDrive\Rayleigh\Lab Data\Sunbrick station\dark current Keithley\SS\light JV Keithley")
dark_base  = Path(r"C:\Users\RahaKhosravi\SynologyDrive\Rayleigh\Lab Data\Sunbrick station\dark current Dark JSc")
 
# Use separate areas for normalization
cell_area_light_cm2 = 0.192   # shadow-mask area (LIGHT JV)
cell_area_dark_cm2  = 0.6303   # full device area (DARK JV)
 
pixel_labels          = ["a","b","c","d"]
pick_latest_per_mode  = True
 
RSH_V_WINDOW_FALLBACK = 0.10   # used for DARK shunt; fallback for LIGHT if no Voc
RS_I_FRAC_OF_ISC      = 0.10
 
# ── HELPERS ─────────────────────────────────────────────
TIMESTAMP_RE = re.compile(r"(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})")
PIXEL_RE     = re.compile(r"\b([abcd])(?:-rev)?\b", re.IGNORECASE)
 
def safe_timestamp_from_name(path):
    name = os.path.basename(path)
    m = TIMESTAMP_RE.search(name)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y-%m-%d %H-%M-%S")
        except Exception:
            pass
    try:
        return datetime.fromtimestamp(os.path.getmtime(path))
    except Exception:
        return None
 
def detect_device_id(root):
    parts = str(root).split(os.sep)
    dev_pat = re.compile(r"#?(B\d{2}-\d{2}-S\d{3}-D\d+)", re.IGNORECASE)
    for p in reversed(parts):
        m = dev_pat.search(p)
        if m:
            return m.group(1).upper()
    for p in reversed(parts):
        if p.startswith("#"):
            return p.lstrip("#").upper()
    for p in reversed(parts):
        m = re.search(r"#?(B\d{2}-\d{2}-[A-Za-z0-9\-]+)", p, re.IGNORECASE)
        if m:
            return m.group(1).upper()
    return "UNKNOWN"
 
def detect_pixel_from_filename(fname, idx):
    m = PIXEL_RE.search(fname)
    return (m.group(1).lower() if m else pixel_labels[idx % 4])
 
def find_column(df, base_names, suffix=""):
    for b in base_names:
        t = b + suffix
        if t in df.columns:
            return t
    return None
 
def normalize_two_sweeps(df_raw, mode, area_cm2):
    """
    Build per-sweep dataframes.
    - Fits will use I_mA computed from current columns (A/mA/µA) if present.
    - If no current columns are present but a Current Density column exists,
      we compute I_mA = J(mA/cm²) * area_cm2 (mode-specific).
    - If the CSV provides Current Density, we carry it through as 'J_mAcm2'
      for plotting (independent of how we computed I_mA).
    """
    out = []
    v_bases  = ["Voltage (V)", "V (V)", "Voltage", "V"]
    iA_bases = ["Current (A)", "I (A)"]
    im_bases = ["Current (mA)", "I (mA)"]
    iu_bases = ["Current (uA)", "I (uA)"]
    j_bases  = [
        "Current Density (mA/cm2)", "J (mA/cm2)", "Current density (mA/cm2)",
        "Current Density (mA/cm^2)", "J (mA/cm^2)", "Current density (mA/cm^2)",
        "Current Density (mA/cm²)",  "J (mA/cm²)",  "Current density (mA/cm²)"
    ]
 
    # two-sweep files: base columns + ".1" for reverse
    v_f  = find_column(df_raw, v_bases, "")
    iA_f = find_column(df_raw, iA_bases, "")
    im_f = find_column(df_raw, im_bases, "")
    iu_f = find_column(df_raw, iu_bases, "")
    j_f  = find_column(df_raw, j_bases, "")
 
    v_r  = find_column(df_raw, v_bases, ".1")
    iA_r = find_column(df_raw, iA_bases, ".1")
    im_r = find_column(df_raw, im_bases, ".1")
    iu_r = find_column(df_raw, iu_bases, ".1")
    j_r  = find_column(df_raw, j_bases, ".1")
 
    def make_df(v_col, iA_col, imA_col, iuA_col, j_col, sweep_name):
        if v_col is None:
            return None
        v = df_raw[v_col].astype(float)
 
        # Prefer CURRENT columns for fits; fall back to J if needed
        I_mA = None
        if iA_col is not None:
            I_mA = df_raw[iA_col].astype(float) * 1000.0       # A -> mA
        elif imA_col is not None:
            I_mA = df_raw[imA_col].astype(float)               # mA
        elif iuA_col is not None:
            I_mA = df_raw[iuA_col].astype(float) / 1000.0      # µA -> mA
        elif j_col is not None:
            I_mA = df_raw[j_col].astype(float) * area_cm2      # mA/cm² * cm² -> mA
 
        if I_mA is None:
            return None
 
        df = pd.DataFrame({"Voltage": v, "I_mA": I_mA}).dropna()
        if df.empty:
            return None
 
        # Carry density for plotting if available in CSV
        if j_col is not None:
            df["J_mAcm2"] = df_raw[j_col].astype(float)
 
        df["sweep"] = sweep_name
        df["mode"]  = mode
        return df
 
    fwd = make_df(v_f, iA_f, im_f, iu_f, j_f, "Fwd")
    rev = make_df(v_r, iA_r, im_r, iu_r, j_r, "Rev")
    if fwd is not None: out.append(fwd)
    if rev is not None: out.append(rev)
    return out
 
def estimate_voc(df_mode):
    if df_mode is None or df_mode.empty:
        return None
    d = df_mode.copy()
    d["I"] = d["I_mA"] / 1000.0
    d = d.dropna(subset=["Voltage","I"]).sort_values("I")
    try:
        return float(np.interp(0.0, d["I"].values, d["Voltage"].values))
    except Exception:
        return None
 
def estimate_isc(df_light):
    if df_light is None or df_light.empty:
        return None
    d = df_light.copy()
    d["I"] = d["I_mA"] / 1000.0
    d = d.dropna(subset=["Voltage","I"]).sort_values("Voltage")
    try:
        return float(np.interp(0.0, d["Voltage"].values, d["I"].values))
    except Exception:
        return None
 
def compute_Rs_from_light(df_light, area_cm2):
    """Fit near I≈0; return Rs in Ω and Ω·cm² (normalized with given area)."""
    if df_light is None or df_light.empty:
        return {}
    d = df_light.copy()
    d["I"] = d["I_mA"] / 1000.0
    Voc = estimate_voc(d)
    Isc = estimate_isc(d)
    if Isc is None or Isc == 0:
        return {"Voc": Voc, "Isc": Isc, "n_Rs": 0}
    iwin = RS_I_FRAC_OF_ISC * abs(Isc)
    sel = d[(d["I"] >= -iwin) & (d["I"] <= iwin)].drop_duplicates(subset=["I"])
    sel = sel.iloc[(sel["I"].abs()).argsort()[:10]]
    if len(sel) < 4:
        return {"Voc": Voc, "Isc": Isc, "n_Rs": len(sel)}
    slope, _, _, _, _ = linregress(sel["I"].values, sel["Voltage"].values)
    out = {"Voc": Voc, "Isc": Isc, "n_Rs": len(sel)}
    if slope:
        out["Rs_ohm"] = abs(slope)
        out["Rs_ohmcm2"] = out["Rs_ohm"] * area_cm2
    return out
 
def compute_Rsh_symmetric(df_mode, area_cm2, direction, voc_ref):
    """
    Linear I–V fit near 0 V. Uses I (A) for the fit and reports Ω and Ω·cm².
    Dark shunt uses fixed ±RSH_V_WINDOW_FALLBACK; Light can use ±0.1|Voc|.
    """
    if df_mode is None or df_mode.empty:
        return {}
    d = df_mode.copy()
    d["I"] = d["I_mA"] / 1000.0
 
    vwin = 0.1*abs(voc_ref) if (voc_ref is not None and abs(voc_ref) > 0) else RSH_V_WINDOW_FALLBACK
    if direction == "forward":
        sel = d[(d["Voltage"] >= 0) & (d["Voltage"] <= vwin)]
    elif direction == "reverse":
        sel = d[(d["Voltage"] >= -vwin) & (d["Voltage"] <= 0)]
    else:
        return {}
 
    sel = sel.drop_duplicates(subset=["Voltage"])
    sel = sel.iloc[(sel["Voltage"].abs()).argsort()[:10]]
    if len(sel) < 4:
        return {}
 
    slope, intercept, _, _, _ = linregress(sel["Voltage"].values, sel["I"].values)
    out = {"n_Rsh": len(sel), "Rsh_fit_slope": slope, "Rsh_fit_intercept": intercept, "vwin_used": vwin}
    if slope:
        Rsh = abs(1.0 / slope)           # Ω
        out["Rsh_ohm"] = Rsh
        out["Rsh_ohmcm2"] = Rsh * area_cm2
    return out
 
def load_measurements(base_path, mode):
    """Load CSVs under .../data folders; normalize per-sweep frames."""
    # Choose the area used ONLY when we need to convert J -> I (fits always use current if present)
    area_for_mode = cell_area_light_cm2 if mode == "Light" else cell_area_dark_cm2
 
    rows = []
    for root, _, files in os.walk(base_path):
        if Path(root).name.lower() != "data":
            continue
        csvs = [f for f in files if f.lower().endswith(".csv")]
        csvs.sort()
        for idx, fname in enumerate(csvs):
            fpath = os.path.join(root, fname)
            try:
                raw = pd.read_csv(fpath)
                has_voltage = any(("voltage" in c.lower()) or (c.strip().lower() in ["v","voltage","voltage (v)","v (v)"]) for c in raw.columns)
                if not has_voltage:
                    continue
                sweeps = normalize_two_sweeps(raw, mode, area_for_mode)
                if not sweeps:
                    continue
                device_id = detect_device_id(root)
                pixel_id  = detect_pixel_from_filename(fname, idx)
                ts        = safe_timestamp_from_name(fpath)
                for df in sweeps:
                    df2 = df.copy()
                    df2["device_id"]   = device_id
                    df2["pixel_id"]    = pixel_id
                    df2["source_file"] = fpath
                    df2["timestamp"]   = ts
                    rows.append({
                        "device_id": device_id,
                        "pixel_id":  pixel_id,
                        "mode":      df2["mode"].iloc[0],
                        "sweep":     df2["sweep"].iloc[0],
                        "timestamp": ts,
                        "df":        df2,
                        "source_file": fpath
                    })
            except Exception as e:
                print(f"❌ Failed to read {fpath}: {e}")
    return rows
 
# ── LOAD ────────────────────────────────────────────────
plt.close("all")  # ensure no stale open figures
light_rows = load_measurements(light_base, "Light")
dark_rows  = load_measurements(dark_base,  "Dark")
all_rows   = light_rows + dark_rows
if not all_rows:
    raise SystemExit("No JV CSVs found.")
 
plot_df = pd.concat([r["df"] for r in all_rows], ignore_index=True)
plot_df["device_id"] = plot_df["device_id"].astype(str).str.lstrip("#").str.upper()
 
# ── KEEP LATEST PER (device,pixel,mode) ────────────────
if pick_latest_per_mode:
    plot_df['timestamp_idx'] = plot_df.groupby(['device_id','pixel_id','mode'])['timestamp'].transform(max)
    plot_df = plot_df[plot_df['timestamp'] == plot_df['timestamp_idx']].drop(columns='timestamp_idx').reset_index(drop=True)
 
if plot_df.empty:
    raise SystemExit("After filtering, nothing left to plot.")
 
# ── METRICS PER PIXEL ───────────────────────────────────
metrics = []
rsh_results = {}
for (device, pixel), df_pix in plot_df.groupby(["device_id","pixel_id"], sort=True):
    df_light = df_pix[df_pix["mode"] == "Light"].copy()
    df_dark  = df_pix[df_pix["mode"] == "Dark"].copy()
 
    Voc_L = estimate_voc(df_light)
 
    # LIGHT shunt uses 0.192 cm²
    rsh_light_fwd = compute_Rsh_symmetric(df_light, cell_area_light_cm2, "forward", Voc_L)
    rsh_light_rev = compute_Rsh_symmetric(df_light, cell_area_light_cm2, "reverse", Voc_L)
 
    # DARK shunt uses 0.6303 cm² (no Voc)
    rsh_dark_fwd  = compute_Rsh_symmetric(df_dark,  cell_area_dark_cm2,  "forward", None)
    rsh_dark_rev  = compute_Rsh_symmetric(df_dark,  cell_area_dark_cm2,  "reverse", None)
 
    # Series resistance from LIGHT JV → normalize with 0.192 cm²
    rs_res = compute_Rs_from_light(None if df_light.empty else df_light, cell_area_light_cm2)
 
    metrics.append({
        "device_id": device, "pixel_id": pixel,
        "Voc_light_V": Voc_L,
        "Rsh_light_fwd_ohm":    rsh_light_fwd.get("Rsh_ohm"),
        "Rsh_light_fwd_ohmcm2": rsh_light_fwd.get("Rsh_ohmcm2"),
        "Rsh_light_rev_ohm":    rsh_light_rev.get("Rsh_ohm"),
        "Rsh_light_rev_ohmcm2": rsh_light_rev.get("Rsh_ohmcm2"),
        "Rsh_dark_fwd_ohm":     rsh_dark_fwd.get("Rsh_ohm"),
        "Rsh_dark_fwd_ohmcm2":  rsh_dark_fwd.get("Rsh_ohmcm2"),
        "Rsh_dark_rev_ohm":     rsh_dark_rev.get("Rsh_ohm"),
        "Rsh_dark_rev_ohmcm2":  rsh_dark_rev.get("Rsh_ohmcm2"),
        "Rs_ohm": rs_res.get("Rs_ohm"), "Rs_ohmcm2": rs_res.get("Rs_ohmcm2"),
        "Voc_from_light": rs_res.get("Voc"), "Isc_from_light_A": rs_res.get("Isc"),
    })
    rsh_results[(device, pixel)] = {
        'light_fwd': rsh_light_fwd, 'light_rev': rsh_light_rev,
        'dark_fwd':  rsh_dark_fwd,  'dark_rev':  rsh_dark_rev
    }
 
pd.DataFrame(metrics).to_csv("JV_Rs_Rsh_summary.csv", index=False)
 
# ── PLOT: Light | Dark | Dark |J| log ───────────────────
pdf_path = "JV_Light_Dark_SideBySide.pdf"
PIXEL_COLOR = {"a":"tab:blue","b":"tab:red","c":"tab:green","d":"tab:gray"}
FWD_STYLE, REV_STYLE = "-", "--"
MIN_J_mAcm2 = 1e-6  # avoid log(0)
 
def fmt(val):
    if val is None or (isinstance(val, float) and (np.isnan(val) or np.isinf(val))):
        return "—"
    return f"{val:.2f}"
 
with PdfPages(pdf_path) as pdf:
    for device, df_dev in plot_df.groupby("device_id", sort=True):
        fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(24, 8), sharex=True, sharey=False)
        fig.suptitle(f"{device} JV Curves: Light vs. Dark", fontsize=16)
 
        uniq_pixels = sorted(df_dev["pixel_id"].unique())
        ordered = [p for p in ["a","b","c","d"] if p in uniq_pixels] + [p for p in uniq_pixels if p not in list("abcd")]
 
        warned_missing_J = False
 
        for pixel in ordered:
            color  = PIXEL_COLOR.get(str(pixel).lower(), "tab:gray")
            df_pix = df_dev[df_dev['pixel_id'] == pixel]
            df_L   = df_pix[df_pix["mode"] == "Light"]
            df_D   = df_pix[df_pix["mode"] == "Dark"]
 
            # LIGHT: plot J if provided
            if not df_L.empty and "J_mAcm2" in df_L.columns:
                l_fwd = df_L[df_L['sweep']=="Fwd"].sort_values('Voltage')
                l_rev = df_L[df_L['sweep']=="Rev"].sort_values('Voltage')
                if not l_fwd.empty: ax1.plot(l_fwd["Voltage"], l_fwd["J_mAcm2"], color=color, linestyle=FWD_STYLE, lw=1.8, alpha=0.95)
                if not l_rev.empty: ax1.plot(l_rev["Voltage"], l_rev["J_mAcm2"], color=color, linestyle=REV_STYLE, lw=1.8, alpha=0.95)
            elif not warned_missing_J and not df_L.empty:
                print(f"⚠️  {device}: no Current Density column in some LIGHT curves; skipping J plots.")
                warned_missing_J = True
 
            # DARK: plot J if provided
            if not df_D.empty and "J_mAcm2" in df_D.columns:
                d_fwd = df_D[df_D['sweep']=="Fwd"].sort_values('Voltage')
                d_rev = df_D[df_D['sweep']=="Rev"].sort_values('Voltage')
                if not d_fwd.empty: ax2.plot(d_fwd["Voltage"], d_fwd["J_mAcm2"], color=color, linestyle=FWD_STYLE, lw=1.8, alpha=0.95)
                if not d_rev.empty: ax2.plot(d_rev["Voltage"], d_rev["J_mAcm2"], color=color, linestyle=REV_STYLE, lw=1.8, alpha=0.95)
                # log(|J|) panel (mA/cm²)
                for dd, ls in [(d_fwd, FWD_STYLE), (d_rev, REV_STYLE)]:
                    if dd is None or dd.empty: continue
                    J_plot = np.clip(np.abs(dd["J_mAcm2"].values), MIN_J_mAcm2, None)
                    ax3.plot(dd["Voltage"].values, J_plot, color=color, linestyle=ls, lw=1.8, alpha=0.95)
            elif not warned_missing_J and not df_D.empty:
                print(f"⚠️  {device}: no Current Density column in some DARK curves; skipping J plots.")
                warned_missing_J = True
 
        # ---- Formatting
        for ax, title in [(ax1, "Light JV (Current Density)"),
                          (ax2, "Dark JV (Current Density)")]:
            ax.axhline(0, color="k", lw=0.7, alpha=0.4)
            ax.axvline(0, color="k", lw=0.7, alpha=0.4)
            ax.set_title(title)
            ax.set_xlabel("Voltage (V)")
            ax.set_ylabel("Current Density (mA/cm²)")
            ax.grid(True, linestyle="--", alpha=0.55)
 
        ax3.set_title("Dark JV  |J| (log scale)")
        ax3.set_xlabel("Voltage (V)")
        ax3.set_ylabel("[Current Density] (mA/cm²)")
        ax3.set_yscale("log", base=10)
        ax3.yaxis.set_major_locator(LogLocator(base=10.0))
        ax3.yaxis.set_minor_locator(LogLocator(base=10.0, subs=np.arange(2, 10) * 0.1))
        ax3.yaxis.set_major_formatter(LogFormatterMathtext(base=10.0))
        ax3.grid(True, which="both", linestyle="--", alpha=0.55)
 
        # Legends BELOW each axes (lowercase pixel labels)
        pixel_handles = [mlines.Line2D([], [], color=PIXEL_COLOR.get(str(p).lower(), "tab:gray"),
                                       linestyle='-', label=str(p).lower()) for p in ordered]
        style_handles = [
            mlines.Line2D([], [], color="black", linestyle=FWD_STYLE, label="forward"),
            mlines.Line2D([], [], color="black", linestyle=REV_STYLE, label="reverse"),
        ]
        handles = pixel_handles + style_handles
        for ax in (ax1, ax2, ax3):
            ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.18),
                      ncol=max(4, len(pixel_handles) + len(style_handles)), frameon=True)
 
        # Shunt boxes
        y_anch = 0.15
        light_lines = ["Shunt (Ω·cm²)"]
        vwin_dark = RSH_V_WINDOW_FALLBACK
        dark_lines  = [f"Shunt (Ω·cm²)"]
        for p in ordered:
            res = rsh_results.get((device, p), {})
            light_lines.append(f"px {str(p).lower()}: Fwd {fmt(res.get('light_fwd',{}).get('Rsh_ohmcm2'))} | "
                               f"Rev {fmt(res.get('light_rev',{}).get('Rsh_ohmcm2'))}")
            dark_lines.append( f"px {str(p).lower()}: Fwd {fmt(res.get('dark_fwd',{}).get('Rsh_ohmcm2'))} | "
                               f"Rev {fmt(res.get('dark_rev',{}).get('Rsh_ohmcm2'))}")
        box_style = dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.85)
        ax1.text(0.50, y_anch, "\n".join(light_lines), transform=ax1.transAxes,
                 va="bottom", ha="center", fontsize=10, bbox=box_style)
        ax2.text(0.50, y_anch, "\n".join(dark_lines),  transform=ax2.transAxes,
                 va="bottom", ha="center", fontsize=10, bbox=box_style)
 
        # Shared X limits; Y limits from J data
        if not df_dev.empty:
            xmin, xmax = df_dev["Voltage"].min(), df_dev["Voltage"].max()
            xpad = 0.05 * (xmax - xmin if xmax > xmin else 1)
            for ax in (ax1, ax2, ax3):
                ax.set_xlim(xmin - xpad, xmax + xpad)
 
            def set_y_from_J(ax, df_mode):
                if "J_mAcm2" not in df_mode.columns: return
                s = df_mode["J_mAcm2"].dropna()
                if s.empty: return
                ymin, ymax = s.min(), s.max()
                span = ymax - ymin or max(abs(ymax), 1e-6)
                ypad = 0.08 * span
                ax.set_ylim(ymin - ypad, ymax + ypad)
 
            set_y_from_J(ax1, df_dev[df_dev["mode"] == "Light"])
            set_y_from_J(ax2, df_dev[df_dev["mode"] == "Dark"])
 
            # Log y to full decades based on available J
            d = df_dev[df_dev["mode"] == "Dark"]
            if "J_mAcm2" in d.columns and not d["J_mAcm2"].dropna().empty:
                J = np.clip(np.abs(d["J_mAcm2"].values), MIN_J_mAcm2, None)
                lower = 10**np.floor(np.log10(J.min()))
                upper = 10**np.ceil (np.log10(J.max()))
                ax3.set_ylim(lower, upper)
 
        fig.tight_layout(rect=[0, 0.20, 1, 0.95])
        pdf.savefig(fig)
        plt.close(fig)
 
print(f"✅ PDF saved to: {os.path.abspath(pdf_path)}")