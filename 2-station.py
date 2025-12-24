import os
import sys
import threading
import itertools
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from tkinterdnd2 import TkinterDnD, DND_FILES
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from scipy.stats import linregress
import warnings
import re
import traceback
import matplotlib.lines as mlines
from numpy.polynomial import Polynomial

warnings.filterwarnings('ignore')

# ASTM E1036 Shunt Resistance with Forward/Reverse Calculation Functions
def astm_e1036_shunt_fwd_rev(voltages: np.ndarray, currents: np.ndarray) -> tuple:
    """
    Calculate forward and reverse shunt resistance using ASTM E1036 method.
    
    :param voltages: V, either increasing or decreasing
    :param currents: mA, 4th quadrant is power producing
    :return: voc, isc, rsh_fwd, rsh_rev
    """
    df = pd.DataFrame()
    df['v'] = voltages
    df['i'] = currents
    df['v_abs'] = df['v'].abs()
    df['i_abs'] = df['i'].abs()

    voc, isc = astm_e1036_voc_isc(df)
    if voc is None:
        return None, None, None, None

    # Calculate forward and reverse shunt resistance using ASTM method
    rsh_fwd, rsh_rev = astm_e1036_rsh_fwd_rev(df, voc, isc)

    return voc, isc, rsh_fwd, rsh_rev

def astm_e1036_rsh_fwd_rev(df: pd.DataFrame, voc: float, isc: float) -> tuple:
    """
    Calculate forward and reverse shunt resistance according to ASTM E1036 method.
    Enhanced with more robust data selection for improved success rate.
    """
    # Resistance calculation parameters
    linear_range = 0.05  # target 5% of Voc/Isc on either side of axes
    min_pts = 2  # minimum points for linear fit (reduced from 4)
    max_pts = 15  # increased max points for better stability
    fallback_range = 0.15  # fallback to larger range if needed

    # get range limits for shunt resistance  
    shunt_lim = abs(voc * linear_range) if voc and abs(voc) > 0 else 0.1  # fallback voltage window

    # Split data for forward and reverse analysis
    # Forward: positive voltage range (around 0V)
    fwd_df = df[(df['v'] >= 0) & (df['v_abs'] < shunt_lim)]
    # Reverse: negative voltage range (around 0V)
    rev_df = df[(df['v'] <= 0) & (df['v_abs'] < shunt_lim)]

    # Enhanced forward shunt resistance with fallbacks
    if fwd_df.shape[0] < min_pts:
        # Fallback 1: Try larger voltage range
        fallback_lim = abs(voc * fallback_range) if voc and abs(voc) > 0 else 0.2
        fwd_df = df[(df['v'] >= 0) & (df['v_abs'] < fallback_lim)]
        
        if fwd_df.shape[0] < min_pts:
            # Fallback 2: Take smallest positive voltages available
            fwd_df = df[df['v'] >= 0].nsmallest(max(min_pts, 5), 'v_abs')
    
    if fwd_df.shape[0] > max_pts:
        fwd_df = fwd_df.nsmallest(max_pts, 'v_abs')

    # Enhanced reverse shunt resistance with fallbacks
    if rev_df.shape[0] < min_pts:
        # Fallback 1: Try larger voltage range
        fallback_lim = abs(voc * fallback_range) if voc and abs(voc) > 0 else 0.2
        rev_df = df[(df['v'] <= 0) & (df['v_abs'] < fallback_lim)]
        
        if rev_df.shape[0] < min_pts:
            # Fallback 2: Take smallest negative voltages available
            rev_df = df[df['v'] <= 0].nsmallest(max(min_pts, 5), 'v_abs')
    
    if rev_df.shape[0] > max_pts:
        rev_df = rev_df.nsmallest(max_pts, 'v_abs')

    # Calculate forward shunt resistance
    rsh_fwd = None
    if len(fwd_df) >= 2:  # Need at least 2 points for fit
        try:
            fwd_fit = Polynomial.fit(fwd_df['v'], fwd_df['i'], 1)
            slope = fwd_fit.deriv()(0)
            if abs(slope) > 1e-12:  # Avoid division by very small numbers
                rsh_fwd = -1 / slope * 1E3  # convert mA to A
                if rsh_fwd < 0:
                    print(f'Negative forward R_sh measurement: {rsh_fwd:.2f} (too much noise)')
                    rsh_fwd = None
            else:
                print('Forward R_sh: slope too close to zero')
                rsh_fwd = None
        except Exception as e:
            print(f'Forward R_sh calculation failed: {e}')
            rsh_fwd = None

    # Calculate reverse shunt resistance
    rsh_rev = None
    if len(rev_df) >= 2:  # Need at least 2 points for fit
        try:
            rev_fit = Polynomial.fit(rev_df['v'], rev_df['i'], 1)
            slope = rev_fit.deriv()(0)
            if abs(slope) > 1e-12:  # Avoid division by very small numbers
                rsh_rev = -1 / slope * 1E3  # convert mA to A
                if rsh_rev < 0:
                    print(f'Negative reverse R_sh measurement: {rsh_rev:.2f} (too much noise)')
                    rsh_rev = None
            else:
                print('Reverse R_sh: slope too close to zero')
                rsh_rev = None
        except Exception as e:
            print(f'Reverse R_sh calculation failed: {e}')
            rsh_rev = None

    return rsh_fwd, rsh_rev

def astm_e1036_voc_isc(df: pd.DataFrame) -> tuple:
    """
    Calculate Voc and Isc according to ASTM E1036.
    Returns early if data does not approach either axis.
    """
    direction = 'Forward' if df['v'].iat[-1] > df['v'].iat[0] else 'Reverse'

    # Isc, Voc estimates
    i_min_ind = df['i_abs'].idxmin()
    v_min_ind = df['v_abs'].idxmin()
    voc_est = df['v'][i_min_ind]
    isc_est = df['i'][v_min_ind]

    voc_curr_limit = abs(isc_est * 0.001)  # limit defined in standard
    isc_volt_limit = abs(voc_est * 0.005)  # limit defined in standard
    linear_pts = 4  # standard says "several", pvlib defaults to three

    # confirm IV data is close enough to axes
    if np.sign(df['v'].iat[0]) == np.sign(df['v'].iat[-1]):  # same sign ie doesn't cross 0V
        if df['v_abs'][v_min_ind] > isc_volt_limit:  # smallest voltage not close enough to zero
            print(f'{direction} Data does not cross or touch 0V, cannot calculate results')
            return None, None
        else:
            print(f'Treating voltage under {isc_volt_limit * 1000:.1f} mV as zero')

    if np.sign(df['i'].iat[0]) == np.sign(df['i'].iat[-1]):  # same sign ie doesn't cross 0mA
        if df['i_abs'][i_min_ind] > voc_curr_limit:  # smallest current not close enough to zero
            print(f'{direction} Data does not cross or touch 0mA, cannot calculate results')
            return None, None
        else:
            print(f'Treating current under {voc_curr_limit * 1000:.1f} uA as zero')

    # accept the estimates if they are close enough, otherwise perform a linear fit
    if df['i_abs'][i_min_ind] <= voc_curr_limit:
        voc = voc_est
    else:
        voc_df = df.nsmallest(linear_pts, 'i_abs')
        voc_fit = Polynomial.fit(voc_df['i'], voc_df['v'], 1)
        voc = voc_fit(0)

    if df['v_abs'][v_min_ind] <= isc_volt_limit:
        isc = isc_est
    else:
        isc_df = df.nsmallest(linear_pts, 'v_abs')
        isc_fit = Polynomial.fit(isc_df['v'], isc_df['i'], 1)
        isc = isc_fit(0)

    if np.isclose(voc, 0.0):
        print('Voc is zero, cannot calculate results')
        return None, None
    if np.isclose(isc, 0.0):
        print('Isc is zero, cannot calculate results')
        return None, None

    return voc, isc

def astm_e1036_rs_rsh(df: pd.DataFrame, voc: float, isc: float) -> tuple:
    """
    ASTM E1036 does not actually define a procedure to calculate Rs and Rsh.
    This has been developed in the same spirit.
    """
    # Resistance calculation parameters (determined by trial and error)
    linear_range = 0.05  # target 5% of Voc/Isc on either side of axes
    min_pts = 4  # use at least this many pts for linear fit
    max_pts = 10  # use at most this many pts for linear fit

    # get range limits for shunt and series resistance
    series_lim = abs(isc * linear_range)
    shunt_lim = abs(voc * linear_range)

    # find points in range
    series_df = df[(df['i_abs'] < series_lim)]
    shunt_df = df[(df['v_abs'] < shunt_lim)]

    # correct if too few or too many indexes
    if series_df.shape[0] < min_pts:
        series_df = df.nsmallest(min_pts, 'i_abs')
    if series_df.shape[0] > max_pts:
        series_df = df.nsmallest(max_pts, 'i_abs')

    if shunt_df.shape[0] < min_pts:
        shunt_df = df.nsmallest(min_pts, 'v_abs')
    if shunt_df.shape[0] > max_pts:
        shunt_df = df.nsmallest(max_pts, 'v_abs')

    # linear fit
    series_fit = Polynomial.fit(series_df['v'], series_df['i'], 1)
    shunt_fit = Polynomial.fit(shunt_df['v'], shunt_df['i'], 1)

    # resistance is inverse of slope, convert mA to A to get Ohms
    rs = -1 / series_fit.deriv()(0) * 1E3  # slope same everywhere, take at zero
    rsh = -1 / shunt_fit.deriv()(0) * 1E3

    if rs < 0:
        print('Negative R_s measurement: too much noise')
    if rsh < 0:
        print('Negative R_sh measurement: too much noise')

    return rs, rsh

def astm_e1036_pmp_vmp_imp(df: pd.DataFrame) -> tuple:
    """
    Calculate max power parameters according to ASTM E1036.
    Falls back on measured values if too few points to do proper polynomial fit.
    """
    # Relative limits to define range of MP fit
    mp_fit_min = 0.75  # standard recommends these, but they are just guidelines
    mp_fit_max = 1.15

    # if too few pts around MP, fallback on the measured value
    mp_min_pts = 12  # three times the polynomial's order (arbitrary)

    # start with the measured max power point
    mp_index = df['p'].idxmax()
    pmp_est = df['p'][mp_index]
    vmp_est = df['v'][mp_index]
    imp_est = df['i'][mp_index]

    # filter around max power for a polyfit
    mask = (
            (df['i'] <= mp_fit_max * imp_est) &
            (df['i'] >= mp_fit_min * imp_est) &
            (df['v'] >= mp_fit_min * vmp_est) &
            (df['v'] <= mp_fit_max * vmp_est)
    )
    filtered = df[mask]

    if filtered.shape[0] < mp_min_pts:
        print(f'Too few points for MPP fit, using measured value')
        pmp = pmp_est
        vmp = vmp_est
        imp = imp_est
    else:
        # fit polynomial and find max
        mp_fit = Polynomial.fit(filtered['v'], filtered['p'], 4)  # order defined in standard
        roots = mp_fit.deriv().roots()
        # only consider real roots
        roots = roots.real[abs(roots.imag) < 1e-5]
        # only consider roots in the relevant part of the domain
        roots = roots[(roots < filtered['v'].max()) &
                      (roots > filtered['v'].min())]

        if roots.size == 0:
            print('Problem doing MPP fit, using measured value')
            pmp = pmp_est
            vmp = vmp_est
            imp = imp_est
        else:
            vmp = roots[np.argmax(mp_fit(roots))]
            pmp = mp_fit(vmp)
            imp = pmp / vmp

    return pmp, vmp, imp

def native_multi_folder_dialog(title="Select Folders"):
    """Simple single folder selection using tkinter askdirectory"""
    folder = filedialog.askdirectory(title=title)
    return [folder] if folder else []

class DarkJVAnalyzer:
    def __init__(self):
        self.light_folders = []
        self.dark_folders = []
        self.analysis_thread = None
        self.is_running = False
        
        # Batch selection variables
        self.batch_vars = {}  # Dictionary to store checkbox variables
        self.batch_frame_open = False
        
        # Date selection variables
        self.date_vars = {}  # Dictionary to store date checkbox variables
        self.date_frame_open = False
        self.selected_batch_for_dates = None  # Track which batch is selected for date filtering
        self.batch_dates = {}  # Dictionary to store pre-scanned dates for each batch: {batch_num: {'light': [dates], 'dark': [dates]}}
        
        # Detected cell areas per device (and optionally per mode) gathered from results CSV files
        # Structure: { device_id: { 'light': area_value or None, 'dark': area_value or None } }
        self.detected_cell_areas = {}
        # Cache of per-batch -> per-date -> {'light': area or None, 'dark': area or None}
        self.batch_date_areas = {}
        
        # Base paths for batch scanning - SIMPLIFIED CONFIGURATION
        # Get current user's home directory for cross-user compatibility
        user_home = Path.home()
        username = os.getenv('USERNAME', 'Unknown')  # Get current Windows username
        
        # Try to load team-specific configuration
        team_paths = self.load_team_config()
        
        # Updated paths - use Downloads\devices folder for dual-station setup
        downloads_base = user_home / "Downloads" / "devices"
        self.light_base_path = team_paths.get('light_base') or downloads_base
        self.dark_base_path = team_paths.get('dark_base') or downloads_base
        
        # Selected area values for analysis (from date selections)
        self.selected_light_area = None
        self.selected_dark_area = None
        
        # Log which user is running the application (helpful for team debugging)
        print(f"Dark JV Analyzer started by user: {username}")
        print(f"User home directory: {user_home}")
        print(f"Light JV path: {self.light_base_path}")
        print(f"Dark JV path: {self.dark_base_path}")
        if team_paths.get('config_loaded'):
            print("✓ Team configuration loaded successfully")
        else:
            print("i Using default SynologyDrive configuration")
        
        self.window = TkinterDnD.Tk()  # Use TkinterDnD instead of regular Tk
        self.window.title("Dark JV Analysis Tool")
        self.window.geometry("1200x800")  # Increased width for side-by-side dropdowns
        self.window.resizable(True, True)
        self.window.minsize(800, 600)  # Set minimum size for UI responsiveness
        
        self.output_folder = tk.StringVar()
        
        # Analysis type selection (stability or fabrication)
        self.analysis_type = tk.StringVar(value="stability")  # Default to stability analysis
        
        # Station selection (ls or sunbrick) for dual-station setup
        self.selected_station = tk.StringVar(value="ls")  # Default to LS station
        
        # Configure custom style for notebook tabs
        self.setup_styles()
        self.create_widgets()
        
        # Auto-refresh batches when app starts
        self.window.after(1000, self.refresh_batches)  # Delay to allow UI to load first
        
    def load_team_config(self):
        """
        Load team-specific configuration from team_config.py if it exists.
        This allows each team member to customize paths without modifying the main code.
        """
        try:
            # Try to import team configuration
            import team_config
            team_paths = team_config.get_team_paths()
            team_paths['config_loaded'] = True
            return team_paths
        except ImportError:
            # team_config.py doesn't exist - use defaults
            return {'config_loaded': False}
        except Exception as e:
            print(f"Warning: Error loading team configuration: {e}")
            return {'config_loaded': False}
        
    def setup_styles(self):
        """Configure custom styles for better visibility"""
        style = ttk.Style()
        
        # Configure notebook tab style for better visibility
        style.theme_use('clam')  # Use a modern theme
        
        # Custom tab styling - larger tabs with better colors
        style.configure('Custom.TNotebook.Tab',
                       padding=[20, 12],  # Increase padding for larger tabs
                       font=('Arial', 11, 'bold'),  # Larger, bold font
                       background='#E8E8E8',  # Light grey background
                       foreground='#333333',  # Dark text
                       focuscolor='none')  # Remove focus outline
        
        # Selected tab styling - dark background with white text
        style.map('Custom.TNotebook.Tab',
                 background=[('selected', '#404040'),  # Dark grey when selected
                            ('active', '#606060')],    # Medium grey when hovered
                 foreground=[('selected', 'white'),    # White text when selected
                            ('active', 'white')])      # White text when hovered
        
        # Configure notebook background
        style.configure('Custom.TNotebook',
                       background='#F0F0F0',  # Light background for notebook
                       tabmargins=[5, 5, 5, 0])  # Add margins around tabs
        
        # Configure frame styling for tab content
        style.configure('Tab.TFrame',
                       background='#F8F9FA')  # Light background for tab content
        
    def create_widgets(self):
        # Main title with better styling
        title_label = tk.Label(self.window, text="Dark JV Analysis Tool", 
                              font=('Arial', 18, 'bold'),
                              fg='#2C3E50',  # Dark blue-grey color
                              bg='#F8F9FA')  # Light background
        title_label.pack(pady=15)
        
        # Subtitle with improved styling
        subtitle_label = tk.Label(self.window, 
                                 text="Select your light and dark JV data folders, then run the analysis",
                                 font=('Arial', 11),
                                 fg='#5D6D7E',  # Medium grey
                                 bg='#F8F9FA')
        subtitle_label.pack(pady=5)
        
        # Configure window background
        self.window.configure(bg='#F8F9FA')
        
        # Create notebook with custom style
        self.notebook = ttk.Notebook(self.window, style='Custom.TNotebook')
        self.notebook.pack(fill='both', expand=True, padx=15, pady=15)
        
        # Create tabs
        self.create_data_selection_tab()
        self.create_analysis_tab()
        self.create_results_tab()
        
        # Set focus to first tab
        self.notebook.select(0)
        
        # Bottom frame with improved styling
        bottom_frame = tk.Frame(self.window, bg='#F8F9FA')
        bottom_frame.pack(fill='x', padx=15, pady=10)
        
        tk.Button(bottom_frame, text="Exit", command=self.window.quit, 
                 width=10).pack(side='left')
        tk.Label(bottom_frame, text="v1.0 - Dark JV Analysis GUI", 
                font=('Arial', 8), bg='#F8F9FA').pack(side='right')
        
    def create_data_selection_tab(self):
        tab1 = ttk.Frame(self.notebook)
        self.notebook.add(tab1, text="Data Selection")
        
        # Configure tab background
        tab1.configure(style='Tab.TFrame')
        
        # Create main scrollable container
        main_canvas = tk.Canvas(tab1, bg='#F8F9FA', highlightthickness=0)
        main_scrollbar = ttk.Scrollbar(tab1, orient="vertical", command=main_canvas.yview)
        scrollable_frame = tk.Frame(main_canvas, bg='#F8F9FA')
        
        scrollable_frame.bind(
            "<Configure>",
            lambda e: main_canvas.configure(scrollregion=main_canvas.bbox("all"))
        )
        
        main_canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        main_canvas.configure(yscrollcommand=main_scrollbar.set)
        
        # Pack the canvas and scrollbar
        main_canvas.pack(side="left", fill="both", expand=True, padx=15, pady=10)
        main_scrollbar.pack(side="right", fill="y")
        
        # Add mouse wheel scrolling
        def _on_mousewheel(event):
            main_canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        main_canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        # Create content container within scrollable frame
        content_container = tk.Frame(scrollable_frame, bg='#F8F9FA')
        content_container.pack(fill='both', expand=True)
        
        # Station Selection Frame - NEW: For dual-station setup
        station_section = tk.Frame(content_container, bg='#F8F9FA')
        station_section.pack(fill='x', pady=(0, 15))
        
        # Station selection title
        station_title = tk.Label(station_section, 
                                text="🏭 Station Selection", 
                                font=('Arial', 14, 'bold'),
                                fg='#2C3E50', bg='#F8F9FA')
        station_title.pack(pady=(10, 5))
        
        # Station selection radio buttons
        station_radio_frame = tk.Frame(station_section, bg='#F8F9FA')
        station_radio_frame.pack(pady=5)
        
        tk.Radiobutton(station_radio_frame, text="LS Station", 
                      variable=self.selected_station, value="ls",
                      font=('Arial', 11),
                      bg='#F8F9FA', fg='#2C3E50',
                      selectcolor='#E8F4FD',
                      activebackground='#F8F9FA',
                      activeforeground='#3498DB').pack(side='left', padx=10)
        
        tk.Radiobutton(station_radio_frame, text="Sunbrick Station", 
                      variable=self.selected_station, value="sunbrick",
                      font=('Arial', 11),
                      bg='#F8F9FA', fg='#2C3E50',
                      selectcolor='#E8F4FD',
                      activebackground='#F8F9FA',
                      activeforeground='#3498DB').pack(side='left', padx=10)
        
        # Station info label
        station_info = tk.Label(station_section, 
                               text="Select which measurement station data to analyze (ls or sunbrick subfolder)",
                               font=('Arial', 9, 'italic'),
                               fg='#7F8C8D', bg='#F8F9FA')
        station_info.pack(pady=(5, 10))
        
        # Batch Selection Frame - Above the drag-drop areas with fixed height
        batch_section = tk.Frame(content_container, bg='#F8F9FA')
        batch_section.pack(fill='x', pady=(0, 15))
        
        # Batch selection title with improved styling
        batch_title = tk.Label(batch_section, 
                              text="📋 Batch Selection", 
                              font=('Arial', 14, 'bold'),
                              fg='#2C3E50', bg='#F8F9FA')
        batch_title.pack(pady=(10, 5))
        
        # Create dropdown control frame
        batch_control_frame = tk.Frame(batch_section, bg='#F8F9FA')
        batch_control_frame.pack(fill='x', padx=10, pady=(0, 10))
        
        # Dropdown button with standard tkinter styling
        self.batch_dropdown_btn = tk.Button(batch_control_frame, 
                                           text="Select Batches v", 
                                           command=self.toggle_batch_dropdown,
                                           font=('Arial', 10, 'bold'),
                                           bg='#3498DB', fg='white',
                                           relief='flat', padx=15, pady=5)
        self.batch_dropdown_btn.pack(side='left')

        # Date dropdown button
        self.date_dropdown_btn = tk.Button(batch_control_frame, 
                                          text="Select Date v", 
                                          command=self.toggle_date_dropdown,
                                          font=('Arial', 10, 'bold'),
                                          bg='#9B59B6', fg='white',
                                          relief='flat', padx=15, pady=5,
                                          state='disabled')  # Initially disabled until batch is selected
        self.date_dropdown_btn.pack(side='left', padx=(10, 0))
        
        # Refresh button
        tk.Button(batch_control_frame, text="🔄 Refresh", 
                 command=self.refresh_batches,
                 font=('Arial', 9, 'bold'),
                 bg='#6C757D', fg='white',
                 relief='flat', padx=10, pady=5).pack(side='left', padx=(10, 0))
        
        # Load button
        tk.Button(batch_control_frame, text="📁 Load Selected", 
                 command=self.load_selected_batches,
                 font=('Arial', 9, 'bold'),
                 bg='#28A745', fg='white',
                 relief='flat', padx=15, pady=5).pack(side='left', padx=(10, 0))
        
        # Status label
        self.batch_status_label = tk.Label(batch_control_frame, 
                                          text="Click 'Refresh' to scan for batches", 
                                          font=('Arial', 9),
                                          fg='#6C757D', bg='#FFFFFF')
        self.batch_status_label.pack(side='right', padx=(10, 0))
        
        # Collapsible frames container - side by side layout with height limit
        dropdowns_container = tk.Frame(batch_section, bg='#FFFFFF', height=200)
        dropdowns_container.pack(fill='x', padx=10, pady=(0, 10))
        dropdowns_container.pack_propagate(False)  # Prevent container from expanding beyond height limit
        
        # Create scrollable batch list frame (initially hidden)
        batch_scroll_frame = tk.Frame(dropdowns_container, bg='#F8F9FA', relief='solid', bd=1)
        batch_canvas = tk.Canvas(batch_scroll_frame, bg='#F8F9FA', highlightthickness=0, height=150)
        batch_scrollbar = tk.Scrollbar(batch_scroll_frame, orient="vertical", command=batch_canvas.yview)
        self.batch_list_frame = tk.Frame(batch_canvas, bg='#F8F9FA')
        
        self.batch_list_frame.bind(
            "<Configure>",
            lambda e: batch_canvas.configure(scrollregion=batch_canvas.bbox("all"))
        )
        
        batch_canvas.create_window((0, 0), window=self.batch_list_frame, anchor="nw")
        batch_canvas.configure(yscrollcommand=batch_scrollbar.set)
        
        # Add mouse wheel scrolling support
        def _on_mousewheel_batch(event):
            batch_canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        batch_canvas.bind("<MouseWheel>", _on_mousewheel_batch)
        self.batch_list_frame.bind("<MouseWheel>", _on_mousewheel_batch)
        
        batch_canvas.pack(side="left", fill="both", expand=True)
        batch_scrollbar.pack(side="right", fill="y")
        
        # Store references for toggle function
        self.batch_scroll_frame = batch_scroll_frame
        self.batch_canvas = batch_canvas
        
        # Create scrollable date list frame (initially hidden)
        date_scroll_frame = tk.Frame(dropdowns_container, bg='#E8F4FD', relief='solid', bd=1)
        date_canvas = tk.Canvas(date_scroll_frame, bg='#E8F4FD', highlightthickness=0, height=150)
        date_scrollbar = tk.Scrollbar(date_scroll_frame, orient="vertical", command=date_canvas.yview)
        self.date_list_frame = tk.Frame(date_canvas, bg='#E8F4FD')
        
        self.date_list_frame.bind(
            "<Configure>",
            lambda e: date_canvas.configure(scrollregion=date_canvas.bbox("all"))
        )
        
        date_canvas.create_window((0, 0), window=self.date_list_frame, anchor="nw")
        date_canvas.configure(yscrollcommand=date_scrollbar.set)
        
        # Add mouse wheel scrolling support
        def _on_mousewheel_date(event):
            date_canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        date_canvas.bind("<MouseWheel>", _on_mousewheel_date)
        self.date_list_frame.bind("<MouseWheel>", _on_mousewheel_date)
        
        date_canvas.pack(side="left", fill="both", expand=True)
        date_scrollbar.pack(side="right", fill="y")
        
        # Store references for toggle function
        self.date_scroll_frame = date_scroll_frame
        self.date_canvas = date_canvas
        
        # Create side-by-side frame for drag and drop areas
        drag_drop_frame = tk.Frame(scrollable_frame, bg='#F8F9FA')
        drag_drop_frame.pack(fill='both', expand=True, pady=(0, 10))
        
        # Light JV Frame (Left side)
        light_frame = tk.LabelFrame(drag_drop_frame, text="Light JV Data Folders", 
                                   font=('Arial', 11, 'bold'),
                                   fg='#2C3E50',
                                   bg='#FFFFFF',
                                   relief='ridge',
                                   bd=2)
        light_frame.pack(side='left', fill='both', expand=True, padx=(0, 5))
        
        # Square drag and drop area for light
        self.light_listbox = tk.Listbox(light_frame, height=12,  # Increased height for square design
                                       font=('Arial', 10),
                                       bg='#FAFAFA',
                                       selectbackground='#3498DB',
                                       selectforeground='white',
                                       selectmode=tk.EXTENDED)
        self.light_listbox.pack(fill='both', expand=True, padx=10, pady=8)
        
        # Enable drag and drop for light listbox (commented out due to compatibility issues)
        # self.light_listbox.drop_target_register(DND_FILES)
        # self.light_listbox.dnd_bind('<<Drop>>', lambda e: self.handle_drop(e, 'light'))
        
        # Add instruction label for drag and drop
        light_instruction = tk.Label(light_frame, 
                                   text="💡 Drag and drop folders here, or use the buttons below",
                                   font=('Arial', 9, 'italic'),
                                   fg='#7F8C8D',
                                   bg='#FFFFFF')
        light_instruction.pack(pady=(0, 5))
        
        light_btn_frame = tk.Frame(light_frame, bg='#FFFFFF')
        light_btn_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Button(light_btn_frame, text="📁 Add", 
                 command=lambda: self.add_folder('light'),
                 font=('Arial', 9, 'bold'),
                 bg='#27AE60', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='left', padx=2)
        tk.Button(light_btn_frame, text="Remove", 
                 command=lambda: self.remove_folder('light'),
                 font=('Arial', 9, 'bold'),
                 bg='#E74C3C', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='left', padx=2)
        tk.Button(light_btn_frame, text="Clear", 
                 command=lambda: self.clear_folders('light'),
                 font=('Arial', 9, 'bold'),
                 bg='#95A5A6', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='left', padx=2)
        
        # Dark JV Frame (Right side)
        dark_frame = tk.LabelFrame(drag_drop_frame, text="Dark JV Data Folders", 
                                  font=('Arial', 11, 'bold'),
                                  fg='#2C3E50',
                                  bg='#FFFFFF',
                                  relief='ridge',
                                  bd=2)
        dark_frame.pack(side='right', fill='both', expand=True, padx=(5, 0))
        
        # Square drag and drop area for dark
        self.dark_listbox = tk.Listbox(dark_frame, height=12,  # Increased height for square design
                                      font=('Arial', 10),
                                      bg='#FAFAFA',
                                      selectbackground='#3498DB',
                                      selectforeground='white',
                                      selectmode=tk.EXTENDED)
        self.dark_listbox.pack(fill='both', expand=True, padx=10, pady=8)
        
        # Enable drag and drop for dark listbox (commented out due to compatibility issues)
        # self.dark_listbox.drop_target_register(DND_FILES)
        # self.dark_listbox.dnd_bind('<<Drop>>', lambda e: self.handle_drop(e, 'dark'))
        
        # Add instruction label for drag and drop
        dark_instruction = tk.Label(dark_frame, 
                                  text="💡 Drag and drop folders here, or use the buttons below",
                                  font=('Arial', 9, 'italic'),
                                  fg='#7F8C8D',
                                  bg='#FFFFFF')
        dark_instruction.pack(pady=(0, 5))
        
        dark_btn_frame = tk.Frame(dark_frame, bg='#FFFFFF')
        dark_btn_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Button(dark_btn_frame, text="📁 Add", 
                 command=lambda: self.add_folder('dark'),
                 font=('Arial', 9, 'bold'),
                 bg='#27AE60', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='left', padx=2)
        tk.Button(dark_btn_frame, text="Remove", 
                 command=lambda: self.remove_folder('dark'),
                 font=('Arial', 9, 'bold'),
                 bg='#E74C3C', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='left', padx=2)
        tk.Button(dark_btn_frame, text="Clear", 
                 command=lambda: self.clear_folders('dark'),
                 font=('Arial', 9, 'bold'),
                 bg='#95A5A6', fg='white',
                 relief='flat', padx=8, pady=4).pack(side='right', padx=2)
        
        # Bottom section for output folder and start button (always visible)
        bottom_section = tk.Frame(scrollable_frame, bg='#F8F9FA')
        bottom_section.pack(fill='x', pady=(10, 0), side='bottom')
        
        # Output folder selection
        output_frame = tk.LabelFrame(bottom_section, text="Output Folder", 
                                    font=('Arial', 11, 'bold'),
                                    fg='#2C3E50',
                                    bg='#FFFFFF',
                                    relief='ridge',
                                    bd=2)
        output_frame.pack(fill='x', pady=(0, 10))
        
        output_entry_frame = tk.Frame(output_frame, bg='#FFFFFF')
        output_entry_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Entry(output_entry_frame, textvariable=self.output_folder, 
                font=('Arial', 10),
                state='readonly', bg='#F8F9FA').pack(side='left', fill='x', expand=True)
        tk.Button(output_entry_frame, text="📁 Browse", 
                 command=self.select_output_folder,
                 font=('Arial', 9, 'bold'),
                 bg='#3498DB', fg='white',
                 relief='flat', padx=15, pady=6).pack(side='right', padx=(10, 0))
        
        # Start Analysis button
        start_frame = tk.Frame(bottom_section, bg='#F8F9FA')
        start_frame.pack(fill='x')
        
        # Analysis Type Selection Frame
        analysis_type_frame = tk.Frame(start_frame, bg='#F8F9FA')
        analysis_type_frame.pack(pady=(10, 15))
        
        tk.Label(analysis_type_frame, text="Select Analysis Type:", 
                font=('Arial', 11, 'bold'), fg='#2C3E50', bg='#F8F9FA').pack(pady=(0, 10))
        
        # Analysis type buttons frame
        button_frame = tk.Frame(analysis_type_frame, bg='#F8F9FA')
        button_frame.pack()
        
        # Stability Analysis Button
        self.stability_btn = tk.Button(button_frame, text="📊 Start Stability Analysis\n(5 Graphs)", 
                                      command=lambda: self.set_analysis_type_and_start("stability"),
                                      bg='#17A2B8', fg='white',
                                      font=('Arial', 10, 'bold'), width=22, height=3,
                                      relief='flat', padx=15, pady=5)
        self.stability_btn.pack(side='left', padx=10)
        
        # Fabrication Analysis Button
        self.fabrication_btn = tk.Button(button_frame, text="🔧 Start Fabrication Analysis\n(3 Graphs)", 
                                        command=lambda: self.set_analysis_type_and_start("fabrication"),
                                        bg='#6C757D', fg='white',
                                        font=('Arial', 10, 'bold'), width=22, height=3,
                                        relief='flat', padx=15, pady=5)
        self.fabrication_btn.pack(side='left', padx=10)
        
        # Analysis Type Status Label
        self.analysis_type_label = tk.Label(analysis_type_frame, text="Current: Stability Analysis (5 Graphs)", 
                                           font=('Arial', 10, 'italic'), fg='#17A2B8', bg='#F8F9FA')
        self.analysis_type_label.pack(pady=(10, 0))
        
        # Removed Start Analysis button - analysis now starts directly from analysis type buttons
        
    def create_analysis_tab(self):
        """Create the analysis control tab"""
        tab2 = ttk.Frame(self.notebook)
        self.notebook.add(tab2, text="Analysis")
        
        # Options frame with improved styling
        options_frame = tk.LabelFrame(tab2, text="Analysis Options", 
                                     font=('Arial', 11, 'bold'),
                                     fg='#2C3E50',
                                     bg='#FFFFFF',
                                     relief='ridge',
                                     bd=2)
        options_frame.pack(fill='x', padx=15, pady=15)
        
        self.limit_devices = tk.BooleanVar(value=True)
        tk.Checkbutton(options_frame, text="Process only first 10 devices (for testing)", 
                       variable=self.limit_devices, bg='#FFFFFF').pack(anchor='w', padx=5, pady=2)
        
        self.verbose = tk.BooleanVar(value=True)
        tk.Checkbutton(options_frame, text="Generate detailed progress log", 
                       variable=self.verbose, bg='#FFFFFF').pack(anchor='w', padx=5, pady=2)
        
        # Option to use dynamically detected cell areas from per-device results files
        self.use_detected_areas = tk.BooleanVar(value=True)
        tk.Checkbutton(options_frame, text="Use detected 'Cell Area (cm2)' from results CSV (fallback to defaults if missing)",
                       variable=self.use_detected_areas, bg='#FFFFFF').pack(anchor='w', padx=5, pady=2)
        
        # Progress section (moved up, no control buttons here)
        progress_frame = tk.LabelFrame(tab2, text="Progress & Output", 
                                      font=('Arial', 11, 'bold'),
                                      fg='#2C3E50',
                                      bg='#FFFFFF',
                                      relief='ridge',
                                      bd=2)
        progress_frame.pack(fill='both', expand=True, padx=15, pady=(0, 15))
        
        # Progress bar and status
        progress_top_frame = tk.Frame(progress_frame, bg='#FFFFFF')
        progress_top_frame.pack(fill='x', padx=10, pady=8)
        
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(progress_top_frame, variable=self.progress_var, 
                                           maximum=100)
        self.progress_bar.pack(fill='x', pady=(0, 5))
        
        self.status_label = tk.Label(progress_top_frame, text="Ready to start analysis...", 
                                    anchor='w', bg='#FFFFFF',
                                    font=('Arial', 10))
        self.status_label.pack(fill='x')
        
        # Log area
        log_label = tk.Label(progress_frame, text="Analysis Log:", anchor='w', 
                            font=('Arial', 10, 'bold'),
                            bg='#FFFFFF')
        log_label.pack(fill='x', padx=10, pady=(10, 2))
        
        self.log_text = scrolledtext.ScrolledText(progress_frame, height=12, state='disabled',
                                                 bg='#F8F9FA')
        self.log_text.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        
        # Control buttons frame (moved to bottom, below logs)
        control_frame = tk.LabelFrame(tab2, text="Analysis Control", 
                                     font=('Arial', 11, 'bold'),
                                     fg='#2C3E50',
                                     bg='#FFFFFF',
                                     relief='ridge',
                                     bd=2)
        control_frame.pack(fill='x', padx=15, pady=(0, 15))
        
        btn_frame = tk.Frame(control_frame, bg='#FFFFFF')
        btn_frame.pack(pady=15)
        
        # Removed Start Analysis button - analysis now starts directly from analysis type buttons
        # Only keeping Stop Analysis button for stopping running analysis
        
        self.stop_btn = tk.Button(btn_frame, text="⏹️ Stop Analysis", 
                                 command=self.stop_analysis, bg='#DC3545', fg='white',
                                 font=('Arial', 11, 'bold'), width=18, height=2, 
                                 state='disabled', relief='flat', padx=20, pady=8)
        self.stop_btn.pack(padx=10)
        
    def create_results_tab(self):
        """Create the results tab"""
        tab3 = ttk.Frame(self.notebook)
        self.notebook.add(tab3, text="Results")
        
        results_frame = tk.LabelFrame(tab3, text="Generated Files", 
                                     font=('Arial', 11, 'bold'),
                                     fg='#2C3E50',
                                     bg='#FFFFFF',
                                     relief='ridge',
                                     bd=2)
        results_frame.pack(fill='x', padx=15, pady=15)
        
        # CSV results with improved styling
        csv_frame = tk.Frame(results_frame, bg='#FFFFFF')
        csv_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Label(csv_frame, text="CSV Results:", width=15, anchor='w',
                font=('Arial', 10, 'bold'),
                fg='#2C3E50', bg='#FFFFFF').pack(side='left')
        self.csv_path = tk.StringVar()
        tk.Entry(csv_frame, textvariable=self.csv_path, state='readonly',
                font=('Arial', 10),
                bg='#F8F9FA').pack(side='left', fill='x', expand=True, padx=8)
        self.open_csv_btn = tk.Button(csv_frame, text="Open CSV", 
                                     command=self.open_csv, state='disabled',
                                     font=('Arial', 9, 'bold'),
                                     bg='#17A2B8', fg='white',
                                     relief='flat', padx=15, pady=6)
        self.open_csv_btn.pack(side='right')
        
        # PDF results with improved styling
        pdf_frame = tk.Frame(results_frame, bg='#FFFFFF')
        pdf_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Label(pdf_frame, text="JV Analysis PDF:", width=15, anchor='w',
                font=('Arial', 10, 'bold'),
                fg='#2C3E50', bg='#FFFFFF').pack(side='left')
        self.pdf_path = tk.StringVar()
        tk.Entry(pdf_frame, textvariable=self.pdf_path, state='readonly',
                font=('Arial', 10),
                bg='#F8F9FA').pack(side='left', fill='x', expand=True, padx=8)
        self.open_pdf_btn = tk.Button(pdf_frame, text="Open PDF", 
                                     command=self.open_pdf, state='disabled',
                                     font=('Arial', 9, 'bold'),
                                     bg='#DC3545', fg='white',
                                     relief='flat', padx=15, pady=6)
        self.open_pdf_btn.pack(side='right')
        
        # Correlation PDF results with improved styling  
        correlation_pdf_frame = tk.Frame(results_frame, bg='#FFFFFF')
        correlation_pdf_frame.pack(fill='x', padx=10, pady=8)
        
        tk.Label(correlation_pdf_frame, text="Correlation PDF:", width=15, anchor='w',
                font=('Arial', 10, 'bold'),
                fg='#2C3E50', bg='#FFFFFF').pack(side='left')
        self.correlation_pdf_path = tk.StringVar()
        tk.Entry(correlation_pdf_frame, textvariable=self.correlation_pdf_path, state='readonly',
                font=('Arial', 10),
                bg='#F8F9FA').pack(side='left', fill='x', expand=True, padx=8)
        self.open_correlation_pdf_btn = tk.Button(correlation_pdf_frame, text="Open PDF", 
                                                 command=self.open_correlation_pdf, state='disabled',
                                                 font=('Arial', 9, 'bold'),
                                                 bg='#28A745', fg='white',
                                                 relief='flat', padx=15, pady=6)
        self.open_correlation_pdf_btn.pack(side='right')
        
        # Output folder button
        output_btn_frame = tk.Frame(results_frame)
        output_btn_frame.pack(fill='x', padx=5, pady=10)
        
        self.open_output_btn = tk.Button(output_btn_frame, text="Open Output Folder", 
                                        command=self.open_output_folder, state='disabled',
                                        font=('Arial', 10, 'bold'))
        self.open_output_btn.pack()
    
    def select_multiple_folders(self, folder_type):
        """Native Windows multi-folder selection dialog with Ctrl+click support"""
        try:
            # Use native Windows dialog for true multi-folder selection
            title = f"Select {folder_type.title()} JV Data Folders - Hold Ctrl and click to select multiple"
            selected_folders = native_multi_folder_dialog(title)
            
            if selected_folders:
                # Add selected folders to the appropriate list
                for folder_path in selected_folders:
                    if folder_type == 'light':
                        if folder_path not in self.light_folders:
                            self.light_folders.append(folder_path)
                    elif folder_type == 'dark':
                        if folder_path not in self.dark_folders:
                            self.dark_folders.append(folder_path)
                
                self.update_folder_list(folder_type)
            
        except Exception as e:
            # Fallback to simple dialog if native dialog fails
            messagebox.showwarning("Warning", 
                                 f"Native Windows dialog failed: {str(e)}\nFalling back to simple selection...")
            self.select_folders_fallback(folder_type)
    
    def select_folders_fallback(self, folder_type):
        """Fallback simple folder selection if native dialog fails"""
        selected_folders = []
        
        while True:
            folder = filedialog.askdirectory(
                title=f'Select {folder_type} JV data folder (Cancel when done):',
                initialdir=str(Path.home())
            )
            
            if not folder:  # User clicked Cancel
                break
                
            if folder not in selected_folders:
                selected_folders.append(folder)
                
            # Ask if user wants to select more folders
            if messagebox.askyesno("Continue Selection", 
                                 f"Selected {len(selected_folders)} folder(s). Select another folder?"):
                continue
            else:
                break
        
        # Add selected folders to the appropriate list
        if selected_folders:
            for folder_path in selected_folders:
                if folder_type == 'light':
                    if folder_path not in self.light_folders:
                        self.light_folders.append(folder_path)
                elif folder_type == 'dark':
                    if folder_path not in self.dark_folders:
                        self.dark_folders.append(folder_path)
            
            self.update_folder_list(folder_type)

    def handle_drop(self, event, folder_type):
        """Handle drag and drop of folders"""
        try:
            # Get the dropped paths
            dropped_paths = self.window.tk.splitlist(event.data)
            
            valid_folders = []
            for path in dropped_paths:
                path = path.strip('{}')  # Remove curly braces if present
                if os.path.isdir(path):
                    valid_folders.append(path)
            
            if not valid_folders:
                messagebox.showwarning("Warning", "No valid folders were dropped!")
                return
            
            # Add the folders to the appropriate list
            added_count = 0
            for folder_path in valid_folders:
                if folder_type == 'light':
                    if folder_path not in self.light_folders:
                        self.light_folders.append(folder_path)
                        added_count += 1
                elif folder_type == 'dark':
                    if folder_path not in self.dark_folders:
                        self.dark_folders.append(folder_path)
                        added_count += 1
            
            # Update the display
            self.update_folder_list(folder_type)
            
            # Show status message in the window (not a popup)
            if added_count > 0:
                status_msg = f"✅ Added {added_count} {folder_type} folder{'s' if added_count != 1 else ''}"
                print(status_msg)  # This will show in console, you can also update a status label if you add one
                
        except Exception as e:
            print(f"Error handling drop: {e}")
            messagebox.showerror("Error", f"Failed to process dropped folders: {str(e)}")

    def add_folder(self, folder_type):
        """Add folders using the multi-selection dialog"""
        self.select_multiple_folders(folder_type)
    
    def remove_folder(self, folder_type):
        """Remove selected folders from the list"""
        if folder_type == 'light':
            selections = self.light_listbox.curselection()
            if selections:
                # Remove in reverse order to maintain correct indices
                for index in reversed(selections):
                    self.light_folders.pop(index)
                self.update_folder_list('light')
            else:
                messagebox.showwarning("Warning", "Please select folder(s) to remove")
        elif folder_type == 'dark':
            selections = self.dark_listbox.curselection()
            if selections:
                # Remove in reverse order to maintain correct indices
                for index in reversed(selections):
                    self.dark_folders.pop(index)
                self.update_folder_list('dark')
            else:
                messagebox.showwarning("Warning", "Please select folder(s) to remove")
    
    def clear_folders(self, folder_type):
        """Clear all folders from the list"""
        if folder_type == 'light':
            self.light_folders.clear()
            self.update_folder_list('light')
        elif folder_type == 'dark':
            self.dark_folders.clear()
            self.update_folder_list('dark')
    
    def update_folder_list(self, folder_type):
        """Update the folder listbox display with icons and folder names only"""
        if folder_type == 'light':
            self.light_listbox.delete(0, tk.END)
            for folder in self.light_folders:
                folder_path = Path(folder)
                # Display folder icon + parent\selected format
                parent_name = folder_path.parent.name if folder_path.parent.name else folder_path.parent
                display_name = f"📁 {parent_name}\\{folder_path.name}"
                self.light_listbox.insert(tk.END, display_name)
        elif folder_type == 'dark':
            self.dark_listbox.delete(0, tk.END)
            for folder in self.dark_folders:
                folder_path = Path(folder)
                # Display folder icon + parent\selected format
                parent_name = folder_path.parent.name if folder_path.parent.name else folder_path.parent
                display_name = f"📁 {parent_name}\\{folder_path.name}"
                self.dark_listbox.insert(tk.END, display_name)
    
    def select_output_folder(self):
        """Select output folder"""
        folder = filedialog.askdirectory(title='Select output folder:')
        if folder:
            self.output_folder.set(folder)
    
    def validate_inputs(self):
        if not self.output_folder.get():
            messagebox.showerror("Error", "Please select an output folder")
            return False
            
        return True
    
    def log_message(self, message):
        """Add message to log"""
        self.log_text.config(state='normal')
        self.log_text.insert(tk.END, message + '\n')
        self.log_text.see(tk.END)
        self.log_text.config(state='disabled')
        self.window.update()
        
        # Also write to file for debugging
        try:
            with open("debug.log", "a", encoding="utf-8") as f:
                f.write(f"{message}\n")
        except:
            pass  # Ignore any file write errors
    
    def set_analysis_type(self, analysis_type):
        """Set the analysis type and update UI accordingly"""
        self.analysis_type.set(analysis_type)
        
        if analysis_type == "stability":
            # Update button styles
            self.stability_btn.config(bg='#17A2B8', fg='white', relief='flat')
            self.fabrication_btn.config(bg='#6C757D', fg='white', relief='flat')
            
            # Update status label
            self.analysis_type_label.config(text="Current: Stability Analysis (5 Graphs)", fg='#17A2B8')
            
        elif analysis_type == "fabrication":
            # Update button styles  
            self.stability_btn.config(bg='#6C757D', fg='white', relief='flat')
            self.fabrication_btn.config(bg='#28A745', fg='white', relief='flat')
            
            # Update status label
            self.analysis_type_label.config(text="Current: Fabrication Analysis (3 Graphs)", fg='#28A745')
    
    def set_analysis_type_and_start(self, analysis_type):
        """Set the analysis type and immediately start the analysis"""
        # Set the analysis type first
        self.set_analysis_type(analysis_type)
        
        # Log the analysis start
        if analysis_type == "stability":
            self.log_message("🚀 Starting Stability Analysis...")
            self.log_message("   → Shows 5 graphs when multiple dates available, 3 graphs otherwise")
        elif analysis_type == "fabrication":
            self.log_message("🚀 Starting Fabrication Analysis...")
            self.log_message("   → Shows 3 graphs (Light JV, Dark Linear, Dark Log) for selected date only")
        
        # Switch to Analysis tab to show progress
        self.notebook.select(1)  # Analysis tab is index 1
        
        # Start the analysis
        self.start_analysis()
    
    def start_analysis(self):
        """Start the analysis"""
        if not self.validate_inputs():
            return
            
        self.is_running = True
        # Disable analysis type buttons during analysis
        self.stability_btn.config(state='disabled')
        self.fabrication_btn.config(state='disabled')
        self.stop_btn.config(state='normal')
        self.open_csv_btn.config(state='disabled')
        self.open_pdf_btn.config(state='disabled')
        self.open_correlation_pdf_btn.config(state='disabled')
        self.open_output_btn.config(state='disabled')
        
        # Clear previous results
        self.csv_path.set("")
        self.pdf_path.set("")
        self.correlation_pdf_path.set("")
        self.log_text.config(state='normal')
        self.log_text.delete(1.0, tk.END)
        self.log_text.config(state='disabled')
        
        # Start analysis in separate thread
        self.analysis_thread = threading.Thread(target=self.run_analysis, daemon=True)
        self.analysis_thread.start()
    
    def stop_analysis(self):
        """Stop the analysis"""
        self.is_running = False
        self.status_label.config(text="Stopping analysis...")
        # Note: In a real implementation, you'd need to terminate the subprocess
        
    def run_analysis(self):
        try:
            self.status_label.config(text="Preparing analysis...")
            self.progress_var.set(0)
            
            output_folder = self.output_folder.get()
            
            # Validate that user has selected at least one folder
            if len(self.light_folders) == 0 and len(self.dark_folders) == 0:
                self.log_message("ERROR: Please select at least one Light JV or Dark JV folder before running analysis.")
                self.status_label.config(text="Error: No folders selected")
                return
            
            self.log_message("Starting Dark JV Analysis...")
            self.log_message(f"Light folders: {len(self.light_folders)}")
            self.log_message(f"Dark folders: {len(self.dark_folders)}")
            self.log_message(f"Output folder: {output_folder}")
            
            self.progress_var.set(25)
            self.status_label.config(text="Running analysis...")
            
            self.run_integrated_analysis(output_folder)
            
        except Exception as e:
            self.log_message(f"Error: {str(e)}")
            self.status_label.config(text=f"Error: {str(e)}")
            
        finally:
            # Re-enable analysis type buttons
            self.stability_btn.config(state='normal')
            self.fabrication_btn.config(state='normal')
            self.stop_btn.config(state='disabled')
            self.is_running = False
    
    def find_oldest_date_folder(self, device_root_folder, exclude_folder=None):
        """Find the oldest date folder in a device root folder"""
        try:
            date_folders = []
            device_root_path = Path(device_root_folder)
            
            for item in device_root_path.iterdir():
                if item.is_dir():
                    # Check if folder name looks like a date (YYYY-MM-DD format)
                    folder_name = item.name
                    if len(folder_name) == 10 and folder_name[4] == '-' and folder_name[7] == '-':
                        try:
                            # Try to parse as date to validate format
                            datetime.strptime(folder_name, '%Y-%m-%d')
                            if exclude_folder is None or item != Path(exclude_folder):
                                date_folders.append(item)
                        except ValueError:
                            continue  # Skip folders that don't match date format
            
            if len(date_folders) >= 1:  # Need at least 1 other folder
                # Sort by folder name (date format sorts chronologically)
                date_folders.sort(key=lambda x: x.name)
                return date_folders[0]  # Return the oldest (first) date folder
            else:
                return None  # No other date folders found
                
        except Exception as e:
            self.log_message(f"Error finding oldest date folder in {device_root_folder}: {e}")
            return None

    def run_integrated_analysis(self, output_folder):
        try:
            self.log_message("📂 Changing to output directory...")
            os.chdir(output_folder)
            
            # Use user-selected folders instead of hardcoded paths
            self.log_message(f"Light folders selected: {self.light_folders}")
            self.log_message(f"Dark folders selected: {self.dark_folders}")
            
            # Load data from all selected folders
            light_rows = []
            dark_rows = []
            oldest_dark_rows = []
            
            # Load light JV data from all selected light folders
            self.log_message("🔍 Starting light JV data loading...")
            for i, light_folder_path in enumerate(self.light_folders):
                try:
                    light_base = Path(light_folder_path)
                    self.log_message(f"📁 [{i+1}/{len(self.light_folders)}] Processing light folder: {light_base}")
                    
                    if not light_base.exists():
                        self.log_message(f"❌ WARNING: Light folder not found: {light_base}")
                        continue
                    
                    self.log_message(f"📞 Calling load_light_jv_data({light_base})")
                    folder_light_rows = self.load_light_jv_data(light_base)
                    light_rows.extend(folder_light_rows)
                    self.log_message(f"✅ Loaded {len(folder_light_rows)} light measurements from {light_base}")
                    
                except Exception as e:
                    self.log_message(f"❌ ERROR loading light data from {light_folder_path}: {e}")
                    import traceback
                    self.log_message(f"❌ Traceback: {traceback.format_exc()}")
            
            # Load dark JV data from all selected dark folders (these are the "latest" folders)
            self.log_message("🔍 Starting dark JV data loading...")
            for i, dark_folder_path in enumerate(self.dark_folders):
                try:
                    dark_base = Path(dark_folder_path)
                    self.log_message(f"📁 [{i+1}/{len(self.dark_folders)}] Processing dark folder: {dark_base}")
                    
                    if not dark_base.exists():
                        self.log_message(f"❌ WARNING: Dark folder not found: {dark_base}")
                        continue
                    
                    self.log_message(f"📞 Calling load_dark_jv_data({dark_base})")
                    folder_dark_rows = self.load_dark_jv_data(dark_base)
                    dark_rows.extend(folder_dark_rows)
                    self.log_message(f"✅ Loaded {len(folder_dark_rows)} latest dark measurements from {dark_base}")
                    
                    # Find and load from oldest date folder for the same device
                    device_root_folder = dark_base.parent  # Go up to device root (e.g., #B25-45-S001-B3)
                    oldest_date_folder = self.find_oldest_date_folder(device_root_folder, exclude_folder=dark_base)
                    
                    if oldest_date_folder and oldest_date_folder != dark_base:
                        self.log_message(f"📁 Loading oldest dark data from: {oldest_date_folder}")
                        folder_oldest_rows = self.load_dark_jv_data(oldest_date_folder)
                        oldest_dark_rows.extend(folder_oldest_rows)
                        self.log_message(f"✅ Loaded {len(folder_oldest_rows)} oldest dark measurements from {oldest_date_folder}")
                    else:
                        self.log_message(f"ℹ️ No older date folder found for device at {device_root_folder}")
                        
                except Exception as e:
                    self.log_message(f"❌ ERROR loading dark data from {dark_folder_path}: {e}")
                    import traceback
                    self.log_message(f"❌ Traceback: {traceback.format_exc()}")
            
            # Check if we have any data
            self.log_message("📊 Data loading summary:")
            self.log_message(f"   Light measurements: {len(light_rows)}")
            self.log_message(f"   Dark measurements: {len(dark_rows)}")
            self.log_message(f"   Oldest dark measurements: {len(oldest_dark_rows)}")
            
            if len(light_rows) == 0 and len(dark_rows) == 0:
                self.log_message("❌ ERROR: No data found in selected folders. Please check folder structure and file formats.")
                self.status_label.config(text="Error: No data loaded")
                return
            
            self.log_message(f"✅ Data loading complete - proceeding with analysis")
            self.log_message(f"Note: Analysis uses the last 4 CSV files from each selected date folder")
            
            self.progress_var.set(60)
            
            plot_df = pd.DataFrame(light_rows + dark_rows)
            
            # Handle oldest dark data separately if available
            oldest_df = pd.DataFrame()
            if oldest_dark_rows:
                oldest_df = pd.DataFrame(oldest_dark_rows)
                oldest_df['data_age'] = 'oldest'
                if len(oldest_df) > 0:
                    oldest_df['timestamp'] = pd.to_datetime(oldest_df['timestamp'], errors='coerce')
                    # Use only_shunt.py style: keep latest measurement for each group
                    oldest_df = oldest_df.sort_values('timestamp').groupby(['device', 'pixel', 'mode', 'sweep']).tail(1)
            
            if len(plot_df) > 0:
                plot_df['timestamp'] = pd.to_datetime(plot_df['timestamp'], errors='coerce')
                plot_df['data_age'] = 'latest'
                # Use only_shunt.py style: keep latest measurement for each group  
                plot_df = plot_df.sort_values('timestamp').groupby(['device', 'pixel', 'mode', 'sweep']).tail(1)
                
                # Backfill missing timestamps from date folder names in source_file (e.g., .../2025-09-11/...)
                try:
                    mask_nat = plot_df['timestamp'].isna()
                    if mask_nat.any() and 'source_file' in plot_df.columns:
                        extracted = plot_df.loc[mask_nat, 'source_file'].astype(str).str.extract(r'(\d{4}-\d{2}-\d{2})')[0]
                        parsed_dates = pd.to_datetime(extracted, errors='coerce')
                        plot_df.loc[mask_nat, 'timestamp'] = parsed_dates
                        self.log_message(f"Filled {int(parsed_dates.notna().sum())} missing timestamps from path dates")
                except Exception as e:
                    self.log_message(f"Timestamp backfill from paths failed: {e}")
                
                # Same for oldest data
                if len(oldest_df) > 0:
                    try:
                        mask_nat = oldest_df['timestamp'].isna()
                        if mask_nat.any() and 'source_file' in oldest_df.columns:
                            extracted = oldest_df.loc[mask_nat, 'source_file'].astype(str).str.extract(r'(\d{4}-\d{2}-\d{2})')[0]
                            parsed_dates = pd.to_datetime(extracted, errors='coerce')
                            oldest_df.loc[mask_nat, 'timestamp'] = parsed_dates
                    except Exception as e:
                        self.log_message(f"Timestamp backfill for oldest data failed: {e}")
                
                # Combine latest and oldest data
                if len(oldest_df) > 0:
                    plot_df = pd.concat([plot_df, oldest_df], ignore_index=True)
                    self.log_message(f"Combined data: {len(plot_df)} total measurements ({sum(plot_df['data_age'] == 'latest')} latest, {sum(plot_df['data_age'] == 'oldest')} oldest)")
                    
                    # Check which devices have both latest and oldest data
                    devices_with_both = set()
                    for device in plot_df['device'].unique():
                        device_data = plot_df[plot_df['device'] == device]
                        ages = set(device_data['data_age'].unique())
                        if 'latest' in ages and 'oldest' in ages:
                            devices_with_both.add(device)
                    
                    self.log_message(f"Devices with both latest and oldest data (5-graph layout): {devices_with_both}")
                else:
                    self.log_message("Using latest data only (3-graph layout)")
            
            unique_devices = plot_df['device'].nunique() if len(plot_df) > 0 else 0
            unique_pixels = len(plot_df.groupby(['device', 'pixel'])) if len(plot_df) > 0 else 0
            
            self.log_message(f"Processing {unique_devices} devices with {unique_pixels} device-pixel combinations")
            
            self.progress_var.set(75)
            
            summary_rows = self.calculate_resistances(plot_df)
            
            if summary_rows:
                summary_df = pd.DataFrame(summary_rows)
                csv_path = "JV_Rs_Rsh_summary.csv"
                summary_df.to_csv(csv_path, index=False)
                self.log_message(f"Saved resistance analysis to: {csv_path}")
                
                self.csv_path.set(str(Path(output_folder) / csv_path))
                self.open_csv_btn.config(state='normal')
            
            self.progress_var.set(90)
            
            self.log_message("Generating JV analysis PDF plots...")
            pdf_path = self.generate_plots(plot_df, summary_rows)
            
            if pdf_path and Path(pdf_path).exists():
                self.pdf_path.set(str(Path(output_folder) / pdf_path))
                self.open_pdf_btn.config(state='normal')
                self.log_message(f"JV Analysis PDF saved to: {pdf_path}")
            
            self.progress_var.set(95)
            
            # Generate correlation plots PDF
            self.log_message("Generating correlation analysis PDF...")
            correlation_pdf_path = self.generate_correlation_plots(summary_rows)
            
            if correlation_pdf_path and Path(correlation_pdf_path).exists():
                self.correlation_pdf_path.set(str(Path(output_folder) / correlation_pdf_path))
                self.open_correlation_pdf_btn.config(state='normal')
                self.log_message(f"Correlation Analysis PDF saved to: {correlation_pdf_path}")
            
            self.progress_var.set(100)
            self.status_label.config(text="Analysis completed successfully!")
            self.log_message("Analysis completed successfully!")
            self.open_output_btn.config(state='normal')
            
            # Automatically switch to Results tab when analysis completes
            self.notebook.select(2)  # Switch to Results tab (index 2: Data Selection=0, Analysis=1, Results=2)
            
        except Exception as e:
            self.log_message(f"Error in analysis: {str(e)}")
            self.status_label.config(text=f"Error: {str(e)}")
    
    def detect_batch_number(self, folder_name):
        """Extract batch number from device folder name like #B25-44-S001-A1"""
        import re
        # Pattern to match batch number in device names like #B25-44-S001-A1
        batch_pattern = re.compile(r"#?B\d{2}-(\d{2})-", re.IGNORECASE)
        match = batch_pattern.search(folder_name)
        if match:
            return match.group(1)  # Return just the batch number (e.g., "44")
        return None
    
    def scan_batch_numbers(self, base_path):
        """Scan a base path for device folders and extract unique batch numbers"""
        batches = set()
        try:
            if not os.path.exists(base_path):
                return batches
                
            for folder_name in os.listdir(base_path):
                folder_path = os.path.join(base_path, folder_name)
                if os.path.isdir(folder_path):
                    batch_num = self.detect_batch_number(folder_name)
                    if batch_num:
                        batches.add(batch_num)
        except Exception as e:
            print(f"Error scanning batch numbers in {base_path}: {e}")
        
        return batches
    
    def scan_dates_for_batch_separate(self, batch_num):
        """Scan for available dates in light and dark paths separately for a specific batch"""
        result = {'light': [], 'dark': []}
        # Initialize area cache dictionary for this batch if not present
        if batch_num not in self.batch_date_areas:
            self.batch_date_areas[batch_num] = {}
        
        try:
            # Use working paths if available, otherwise use defaults
            light_path = getattr(self, 'working_light_path', str(self.light_base_path))
            dark_path = getattr(self, 'working_dark_path', str(self.dark_base_path))
            
            # Scan light JV dates
            if os.path.exists(light_path):
                light_devices = self.find_devices_for_batch(light_path, batch_num)
                light_dates = set()
                for device in light_devices:
                    device_path = os.path.join(light_path, device)
                    if os.path.exists(device_path) and os.path.isdir(device_path):
                        for item in os.listdir(device_path):
                            item_path = os.path.join(device_path, item)
                            if os.path.isdir(item_path) and self.is_date_folder(item):
                                light_dates.add(item)
                                # Attempt to detect area for this date (light)
                                date_path = os.path.join(device_path, item)
                                area_val = self.detect_cell_area_from_results(Path(date_path))
                                if area_val is not None:
                                    # Store multiple area values per date in lists
                                    self.batch_date_areas[batch_num].setdefault(item, {}).setdefault('light', set()).add(area_val)
                result['light'] = sorted(list(light_dates))
            
            # Scan dark JV dates  
            if os.path.exists(dark_path):
                dark_devices = self.find_devices_for_batch(dark_path, batch_num)
                dark_dates = set()
                for device in dark_devices:
                    device_path = os.path.join(dark_path, device)
                    if os.path.exists(device_path) and os.path.isdir(device_path):
                        for item in os.listdir(device_path):
                            item_path = os.path.join(device_path, item)
                            if os.path.isdir(item_path) and self.is_date_folder(item):
                                dark_dates.add(item)
                                # Attempt to detect area for this date (dark)
                                date_path = os.path.join(device_path, item)
                                area_val = self.detect_cell_area_from_results(Path(date_path))
                                if area_val is not None:
                                    # Store multiple area values per date in lists
                                    self.batch_date_areas[batch_num].setdefault(item, {}).setdefault('dark', set()).add(area_val)
                result['dark'] = sorted(list(dark_dates))
            
            return result
            
        except Exception as e:
            print(f"Error scanning dates separately for batch {batch_num}: {e}")
            return {'light': [], 'dark': []}

    def scan_dates_for_batch(self, batch_num):
        """Scan for available dates in the selected batch folders"""
        dates = set()
        try:
            # Use working paths if available, otherwise use defaults
            light_path = getattr(self, 'working_light_path', str(self.light_base_path))
            dark_path = getattr(self, 'working_dark_path', str(self.dark_base_path))
            
            # Find all device folders for this batch
            light_devices = self.find_devices_for_batch(light_path, batch_num)
            dark_devices = self.find_devices_for_batch(dark_path, batch_num)
            
            # Get common devices present in both light and dark folders
            common_devices = set(light_devices).intersection(set(dark_devices))
            
            # Scan for date folders in each device
            for device in common_devices:
                device_path = os.path.join(light_path, device)
                if os.path.exists(device_path):
                    try:
                        items = os.listdir(device_path)
                        for item in items:
                            item_path = os.path.join(device_path, item)
                            if os.path.isdir(item_path):
                                # Check if folder name looks like a date (YYYY-MM-DD format)
                                if self.is_date_folder(item):
                                    dates.add(item)
                    except Exception as e:
                        print(f"      Error scanning dates in {device_path}: {e}")
                else:
                    print(f"      Device path does not exist: {device_path}")
            
            result = sorted(dates)
            print(f"  Final dates for batch {batch_num}: {result}")
            return result
        except Exception as e:
            print(f"Error scanning dates for batch {batch_num}: {e}")
            return []
    
    def scan_dates_for_multiple_batches(self, batch_numbers):
        """Scan for available dates across multiple batches and return with batch associations"""
        batch_dates = {}  # Dictionary: batch_num -> list of dates
        all_dates = {}    # Dictionary: date -> list of batches that have this date
        
        try:
            for batch_num in batch_numbers:
                dates = self.scan_dates_for_batch(batch_num)
                batch_dates[batch_num] = dates
                
                # Track which batches have each date
                for date in dates:
                    if date not in all_dates:
                        all_dates[date] = []
                    all_dates[date].append(batch_num)
            
            return batch_dates, all_dates
        except Exception as e:
            print(f"Error scanning dates for multiple batches: {e}")
            return {}, {}
    
    def is_date_folder(self, folder_name):
        """Check if folder name matches date pattern (YYYY-MM-DD)"""
        import re
        date_pattern = re.compile(r'^\d{4}-\d{2}-\d{2}$')
        return bool(date_pattern.match(folder_name))
    
    def populate_date_dropdown(self, batch_num):
        """Populate the date dropdown with available dates for the selected batch"""
        try:
            # Clear existing date checkboxes
            for widget in self.date_list_frame.winfo_children():
                widget.destroy()
            self.date_vars.clear()
            
            # Scan for available dates
            available_dates = self.scan_dates_for_batch(batch_num)
            
            if available_dates:
                # Add header label
                header_label = tk.Label(self.date_list_frame, 
                                      text=f"Available dates for Batch {batch_num}:",
                                      font=('Arial', 10, 'bold'),
                                      bg='#E8F4FD',
                                      fg='#2C3E50')
                header_label.pack(anchor='w', padx=10, pady=(5, 2))
                
                # Create checkboxes for each date
                for date in available_dates:
                    # Get area info for this date
                    date_area_dict = self.batch_date_areas.get(batch_num, {}).get(date, {})
                    aL_set = date_area_dict.get('light', set())
                    aD_set = date_area_dict.get('dark', set())
                    
                    # If there are multiple area values, create separate options
                    if len(aL_set) > 1 or len(aD_set) > 1:
                        # Create options for each unique combination
                        for i, (l_area, d_area) in enumerate(itertools.product(
                            sorted(aL_set) if aL_set else [None],
                            sorted(aD_set) if aD_set else [None]
                        )):
                            var = tk.BooleanVar()
                            option_key = f"{date}_{i}"
                            self.date_vars[option_key] = var
                            def fmt_area(a):
                                try:
                                    return f"{a:.3f}" if a is not None else "—"
                                except Exception:
                                    return "—"
                            area_info = f" (L:{fmt_area(l_area)} | D:{fmt_area(d_area)})" if (l_area is not None or d_area is not None) else ""
                            checkbox = tk.Checkbutton(self.date_list_frame, 
                                                       text=f"📅 {date}{area_info}",
                                                       variable=var,
                                                       font=('Arial', 10),
                                                       bg='#E8F4FD',
                                                       activebackground='#D4E6F1',
                                                       command=self.on_specific_date_change)
                            checkbox.pack(anchor='w', padx=20, pady=1)
                    else:
                        # Single area combination - use original logic
                        var = tk.BooleanVar()
                        self.date_vars[date] = var
                        def fmt_area_set(area_set):
                            if not area_set:
                                return "—"
                            sorted_areas = sorted(area_set)
                            if len(sorted_areas) == 1:
                                return f"{sorted_areas[0]:.3f}"
                            else:
                                return "/".join(f"{a:.3f}" for a in sorted_areas)
                        
                        area_info = ""
                        if aL_set or aD_set:
                            area_info = f" (L:{fmt_area_set(aL_set)} | D:{fmt_area_set(aD_set)})"
                        checkbox = tk.Checkbutton(self.date_list_frame, 
                                                   text=f"📅 {date}{area_info}",
                                                   variable=var,
                                                   font=('Arial', 10),
                                                   bg='#E8F4FD',
                                                   activebackground='#D4E6F1',
                                                   command=self.on_specific_date_change)
                        checkbox.pack(anchor='w', padx=20, pady=1)
                
                # Add "All dates" option
                all_var = tk.BooleanVar()
                all_var.set(True)  # Default to selecting all dates
                self.date_vars['ALL'] = all_var
                
                all_checkbox = tk.Checkbutton(self.date_list_frame, 
                                            text="📅 All dates (no filter)",
                                            variable=all_var,
                                            font=('Arial', 10, 'bold'),
                                            bg='#E8F4FD',
                                            activebackground='#D4E6F1',
                                            command=self.on_all_dates_toggle)
                all_checkbox.pack(anchor='w', padx=10, pady=(5, 2))
                
                # Enable the date dropdown button
                self.date_dropdown_btn.config(state='normal')
                self.selected_batch_for_dates = batch_num
                
            else:
                # No dates found
                no_dates_label = tk.Label(self.date_list_frame, 
                                        text=f"No date folders found for Batch {batch_num}",
                                        font=('Arial', 10, 'italic'),
                                        bg='#E8F4FD',
                                        fg='#7F8C8D')
                no_dates_label.pack(anchor='w', padx=10, pady=5)
                
                # Keep date dropdown disabled
                self.date_dropdown_btn.config(state='disabled')
                
        except Exception as e:
            print(f"Error populating date dropdown: {e}")
            # Disable date dropdown on error
            self.date_dropdown_btn.config(state='disabled')
    
    def populate_date_dropdown_for_batches(self, batch_numbers):
        """Populate the date dropdown with available light and dark dates for multiple selected batches"""
        try:
            # Clear existing date checkboxes
            for widget in self.date_list_frame.winfo_children():
                widget.destroy()
            self.date_vars.clear()
            
            # Collect all dates from all selected batches, separated by source
            all_light_dates = set()
            all_dark_dates = set()
            
            for batch_num in batch_numbers:
                dates_data = self.batch_dates.get(batch_num, {'light': [], 'dark': []})
                all_light_dates.update(dates_data['light'])
                all_dark_dates.update(dates_data['dark'])
            
            # Find common dates (dates that exist in both light and dark)
            common_dates = all_light_dates.intersection(all_dark_dates)
            light_only_dates = all_light_dates - all_dark_dates
            dark_only_dates = all_dark_dates - all_light_dates
            
            if common_dates or light_only_dates or dark_only_dates:
                # Add header label
                batch_list = ", ".join(sorted(batch_numbers))
                header_label = tk.Label(self.date_list_frame, 
                                      text=f"Available dates for Batches {batch_list}:",
                                      font=('Arial', 10, 'bold'),
                                      bg='#E8F4FD',
                                      fg='#2C3E50')
                header_label.pack(anchor='w', padx=10, pady=(5, 2))
                
                # Create checkboxes for common dates (both light and dark available)
                for date in sorted(common_dates):
                    # Collect all unique area combinations for this date across batches
                    light_areas = set()
                    dark_areas = set()
                    for b in batch_numbers:
                        date_area_dict = self.batch_date_areas.get(b, {}).get(date, {})
                        light_areas.update(date_area_dict.get('light', set()))
                        dark_areas.update(date_area_dict.get('dark', set()))
                    
                    # If there are multiple area combinations, create separate options
                    if len(light_areas) > 1 or len(dark_areas) > 1:
                        # Create options for each unique combination
                        for i, (l_area, d_area) in enumerate(itertools.product(
                            sorted(light_areas) if light_areas else [None],
                            sorted(dark_areas) if dark_areas else [None]
                        )):
                            var = tk.BooleanVar()
                            option_key = f"{date}_both_{i}"
                            self.date_vars[option_key] = var
                            def fmt_area(a):
                                try:
                                    return f"{a:.3f}" if a is not None else "—"
                                except Exception:
                                    return "—"
                            area_info = f" (L:{fmt_area(l_area)} | D:{fmt_area(d_area)})"
                            checkbox = tk.Checkbutton(self.date_list_frame, 
                                                       text=f"📅 {date}{area_info}",
                                                       variable=var,
                                                       font=('Arial', 10),
                                                       bg='#E8F4FD',
                                                       activebackground='#D4E6F1',
                                                       fg='#27AE60',  # Green for complete data
                                                       command=self.on_specific_date_change)
                            checkbox.pack(anchor='w', padx=20, pady=1)
                    else:
                        # Single area combination - use original logic
                        var = tk.BooleanVar()
                        self.date_vars[f"{date}_both"] = var
                        aL = next(iter(light_areas)) if light_areas else None
                        aD = next(iter(dark_areas)) if dark_areas else None
                        def fmt_area(a):
                            try:
                                return f"{a:.3f}" if a is not None else "—"
                            except Exception:
                                return "—"
                        area_info = f" (L:{fmt_area(aL)} | D:{fmt_area(aD)})" if (aL is not None or aD is not None) else " (Light & Dark JV)"
                        checkbox = tk.Checkbutton(self.date_list_frame, 
                                                   text=f"📅 {date}{area_info}",
                                                   variable=var,
                                                   font=('Arial', 10),
                                                   bg='#E8F4FD',
                                                   activebackground='#D4E6F1',
                                                   fg='#27AE60',  # Green for complete data
                                                   command=self.on_specific_date_change)
                        checkbox.pack(anchor='w', padx=20, pady=1)
                
                # Create checkboxes for light-only dates
                for date in sorted(light_only_dates):
                    # Collect all light areas for this date across batches
                    light_areas = set()
                    for b in batch_numbers:
                        date_area_dict = self.batch_date_areas.get(b, {}).get(date, {})
                        light_areas.update(date_area_dict.get('light', set()))
                    
                    # If multiple areas, create separate options
                    if len(light_areas) > 1:
                        for i, l_area in enumerate(sorted(light_areas)):
                            var = tk.BooleanVar()
                            self.date_vars[f"{date}_light_{i}"] = var
                            def fmt_area(a):
                                try:
                                    return f"{a:.3f}" if a is not None else "—"
                                except Exception:
                                    return "—"
                            area_info = f" (L:{fmt_area(l_area)})"
                            checkbox = tk.Checkbutton(self.date_list_frame, 
                                                       text=f"📅 {date}{area_info}",
                                                       variable=var,
                                                       font=('Arial', 10),
                                                       bg='#E8F4FD',
                                                       activebackground='#D4E6F1',
                                                       fg='#F39C12',  # Orange for partial data
                                                       command=self.on_specific_date_change)
                            checkbox.pack(anchor='w', padx=20, pady=1)
                    else:
                        var = tk.BooleanVar()
                        self.date_vars[f"{date}_light"] = var
                        aL = next(iter(light_areas)) if light_areas else None
                        def fmt_area(a):
                            try:
                                return f"{a:.3f}" if a is not None else "—"
                            except Exception:
                                return "—"
                        area_info = f" (L:{fmt_area(aL)})" if aL is not None else " (Light JV only)"
                        checkbox = tk.Checkbutton(self.date_list_frame, 
                                                   text=f"📅 {date}{area_info}",
                                                   variable=var,
                                                   font=('Arial', 10),
                                                   bg='#E8F4FD',
                                                   activebackground='#D4E6F1',
                                                   fg='#F39C12',  # Orange for partial data
                                                   command=self.on_specific_date_change)
                        checkbox.pack(anchor='w', padx=20, pady=1)
                
                # Create checkboxes for dark-only dates
                for date in sorted(dark_only_dates):
                    # Collect all dark areas for this date across batches
                    dark_areas = set()
                    for b in batch_numbers:
                        date_area_dict = self.batch_date_areas.get(b, {}).get(date, {})
                        dark_areas.update(date_area_dict.get('dark', set()))
                    
                    # If multiple areas, create separate options
                    if len(dark_areas) > 1:
                        for i, d_area in enumerate(sorted(dark_areas)):
                            var = tk.BooleanVar()
                            self.date_vars[f"{date}_dark_{i}"] = var
                            def fmt_area(a):
                                try:
                                    return f"{a:.3f}" if a is not None else "—"
                                except Exception:
                                    return "—"
                            area_info = f" (D:{fmt_area(d_area)})"
                            checkbox = tk.Checkbutton(self.date_list_frame, 
                                                       text=f"📅 {date}{area_info}",
                                                       variable=var,
                                                       font=('Arial', 10),
                                                       bg='#E8F4FD',
                                                       activebackground='#D4E6F1',
                                                       fg='#E74C3C',  # Red for partial data
                                                       command=self.on_specific_date_change)
                            checkbox.pack(anchor='w', padx=20, pady=1)
                    else:
                        var = tk.BooleanVar()
                        self.date_vars[f"{date}_dark"] = var
                        aD = next(iter(dark_areas)) if dark_areas else None
                        def fmt_area(a):
                            try:
                                return f"{a:.3f}" if a is not None else "—"
                            except Exception:
                                return "—"
                        area_info = f" (D:{fmt_area(aD)})" if aD is not None else " (Dark JV only)"
                        checkbox = tk.Checkbutton(self.date_list_frame, 
                                                   text=f"📅 {date}{area_info}",
                                                   variable=var,
                                                   font=('Arial', 10),
                                                   bg='#E8F4FD',
                                                   activebackground='#D4E6F1',
                                                   fg='#E74C3C',  # Red for partial data
                                                   command=self.on_specific_date_change)
                        checkbox.pack(anchor='w', padx=20, pady=1)
                
                # Add "All dates" option
                all_var = tk.BooleanVar()
                all_var.set(True)  # Default to selecting all dates
                self.date_vars['ALL'] = all_var
                
                all_checkbox = tk.Checkbutton(self.date_list_frame, 
                                            text="📅 All dates (no filter)",
                                            variable=all_var,
                                            font=('Arial', 10, 'bold'),
                                            bg='#E8F4FD',
                                            activebackground='#D4E6F1',
                                            command=self.on_all_dates_toggle)
                all_checkbox.pack(anchor='w', padx=10, pady=(5, 2))
                
                # Set all specific dates to checked initially (since "All dates" is checked)
                self.update_specific_dates_from_all()
                
                # Enable the date dropdown button
                self.date_dropdown_btn.config(state='normal')
                self.selected_batch_for_dates = batch_numbers
                
                total_date_options = len(common_dates) + len(light_only_dates) + len(dark_only_dates)
                print(f"Populated date dropdown with {total_date_options} date options")
                
            else:
                # No dates found
                no_dates_label = tk.Label(self.date_list_frame, 
                                        text=f"No date folders found for selected batches",
                                        font=('Arial', 10, 'italic'),
                                        bg='#E8F4FD',
                                        fg='#7F8C8D')
                no_dates_label.pack(anchor='w', padx=10, pady=5)
                
                # Keep date dropdown disabled
                self.date_dropdown_btn.config(state='disabled')
                print("No dates found for selected batches")
                
        except Exception as e:
            print(f"Error populating date dropdown for multiple batches: {e}")
            # Disable date dropdown on error
            self.date_dropdown_btn.config(state='disabled')
    
    def on_all_dates_toggle(self):
        """Handle when 'All dates' checkbox is toggled"""
        try:
            all_checked = self.date_vars.get('ALL', tk.BooleanVar()).get()
            
            if all_checked:
                # If "All dates" is selected, check all specific dates
                for date, var in self.date_vars.items():
                    if date != 'ALL':
                        var.set(True)
            else:
                # If "All dates" is unchecked, uncheck all specific dates
                for date, var in self.date_vars.items():
                    if date != 'ALL':
                        var.set(False)
        except Exception as e:
            print(f"Error in on_all_dates_toggle: {e}")
    
    def on_specific_date_change(self):
        """Handle when a specific date checkbox is toggled"""
        try:
            # Check if all specific dates are selected
            specific_dates = {date: var for date, var in self.date_vars.items() if date != 'ALL'}
            all_specific_checked = all(var.get() for var in specific_dates.values()) if specific_dates else False
            
            # Update "All dates" checkbox accordingly
            if 'ALL' in self.date_vars:
                self.date_vars['ALL'].set(all_specific_checked)
                
        except Exception as e:
            print(f"Error in on_specific_date_change: {e}")
    
    def update_specific_dates_from_all(self):
        """Update all specific date checkboxes based on 'All dates' state"""
        try:
            all_checked = self.date_vars.get('ALL', tk.BooleanVar()).get()
            for date, var in self.date_vars.items():
                if date != 'ALL':
                    var.set(all_checked)
        except Exception as e:
            print(f"Error updating specific dates: {e}")
    
    def on_batch_selection_change(self, batch_num):
        """Handle when a batch checkbox is toggled"""
        try:
            # Get all currently selected batches
            selected_batches = [batch for batch, var in self.batch_vars.items() if var.get()]
            
            if selected_batches:
                # One or more batches selected - populate date dropdown for all selected batches
                self.populate_date_dropdown_for_batches(selected_batches)
            else:
                # No batch selected - disable date dropdown and clear dates
                self.date_dropdown_btn.config(state='disabled')
                self.selected_batch_for_dates = None
                # Clear date dropdown
                for widget in self.date_list_frame.winfo_children():
                    widget.destroy()
                self.date_vars.clear()
                # Hide date dropdown if open
                if self.date_frame_open:
                    self.date_scroll_frame.pack_forget()
                    self.date_dropdown_btn.config(text="📅 Select Date ▼")
                    self.date_frame_open = False
                        
        except Exception as e:
            print(f"Error handling batch selection change: {e}")

    def refresh_batches(self):
        """Scan both light and dark base paths for batch numbers and populate dropdown"""
        try:
            # Reset selected area values when refreshing batches
            self.selected_light_area = None
            self.selected_dark_area = None
            
            self.batch_status_label.config(text="Scanning for batches...")
            self.window.update()
            
            # Use only the specified SynologyDrive paths - convert Path objects to strings
            light_path = str(self.light_base_path)
            dark_path = str(self.dark_base_path)
            
            print(f"Using Light path: {light_path} (exists: {os.path.exists(light_path)})")
            print(f"Using Dark path: {dark_path} (exists: {os.path.exists(dark_path)})")
            
            # Check if paths exist, show helpful error if not
            if not os.path.exists(light_path):
                self.batch_status_label.config(text=f"Light path not found: Check SynologyDrive connection", fg='#DC3545')
                print(f"ERROR: Light path does not exist: {light_path}")
                return
                
            if not os.path.exists(dark_path):
                self.batch_status_label.config(text=f"Dark path not found: Check SynologyDrive connection", fg='#DC3545')
                print(f"ERROR: Dark path does not exist: {dark_path}")
                return
            
            # Scan both folders for batch numbers
            light_batches = self.scan_batch_numbers(light_path)
            dark_batches = self.scan_batch_numbers(dark_path)
            
            # Only keep batches that are present in BOTH folders
            common_batches = light_batches.intersection(dark_batches)
            sorted_batches = sorted(common_batches, key=int) if common_batches else []
            
            # Store working paths for later use
            self.working_light_path = light_path
            self.working_dark_path = dark_path
            
            # Clear existing batch checkboxes and date storage
            for widget in self.batch_list_frame.winfo_children():
                widget.destroy()
            self.batch_vars.clear()
            self.batch_dates.clear()  # Clear stored dates
            
            if sorted_batches:
                # Update status to show scanning progress
                self.batch_status_label.config(text="Scanning batches and dates...", fg='#3498DB')
                self.window.update()
                
                # Pre-scan dates for all common batches (separate light and dark)
                for batch in sorted_batches:
                    try:
                        dates_data = self.scan_dates_for_batch_separate(batch)
                        self.batch_dates[batch] = dates_data
                        light_count = len(dates_data['light'])
                        dark_count = len(dates_data['dark'])
                    except Exception as e:
                        print(f"  Error scanning dates for batch {batch}: {e}")
                        self.batch_dates[batch] = {'light': [], 'dark': []}
                
                # Create checkboxes for each batch
                for i, batch in enumerate(sorted_batches):
                    var = tk.BooleanVar()
                    var.trace('w', lambda *args, b=batch: self.on_batch_selection_change(b))
                    self.batch_vars[batch] = var
                    
                    # Show batch with separate light and dark date counts
                    dates_data = self.batch_dates.get(batch, {'light': [], 'dark': []})
                    light_count = len(dates_data['light'])
                    dark_count = len(dates_data['dark'])
                    
                    if light_count > 0 or dark_count > 0:
                        batch_text = f"Batch {batch} (L:{light_count}, D:{dark_count})"
                    else:
                        batch_text = f"Batch {batch}"
                    
                    checkbox = tk.Checkbutton(self.batch_list_frame, 
                                            text=batch_text,
                                            variable=var,
                                            font=('Arial', 10),
                                            bg='#F8F9FA',
                                            activebackground='#E8F4FD')
                    checkbox.pack(anchor='w', padx=10, pady=2)
                
                # Update final status
                total_dates = sum(len(dates) for dates in self.batch_dates.values())
                self.batch_status_label.config(text=f"Found {len(sorted_batches)} batches with {total_dates} total dates", fg='#28A745')
            else:
                light_count = len(light_batches)
                dark_count = len(dark_batches)
                if light_count == 0 and dark_count == 0:
                    self.batch_status_label.config(text="No data folders found. Check paths in code.", fg='#DC3545')
                else:
                    self.batch_status_label.config(text=f"No common batches (Light: {light_count}, Dark: {dark_count})", fg='#DC3545')
                
            print(f"Light JV batches: {sorted(light_batches, key=int) if light_batches else []}")
            print(f"Dark JV batches: {sorted(dark_batches, key=int) if dark_batches else []}")
            print(f"Common batches: {sorted_batches}")
            
        except Exception as e:
            print(f"Error scanning for batch numbers: {e}")
            self.batch_status_label.config(text="Error scanning batches", fg='#DC3545')
    
    def toggle_batch_dropdown(self):
        """Toggle the visibility of the batch selection list"""
        if self.batch_frame_open:
            # Hide the batch dropdown
            self.batch_scroll_frame.pack_forget()
            self.batch_dropdown_btn.config(text="📋 Select Batches ▼")
            self.batch_frame_open = False
        else:
            # Show the batch dropdown - pack on left side
            self.batch_scroll_frame.pack(side='left', fill='both', expand=True, padx=(0, 5))
            self.batch_dropdown_btn.config(text="📋 Select Batches ▲")
            self.batch_frame_open = True
    
    def load_selected_batches(self):
        """Load all device folders for the selected batches"""
        try:
            # Get selected batches
            selected_batches = [batch for batch, var in self.batch_vars.items() if var.get()]
            
            if not selected_batches:
                messagebox.showwarning("No Selection", "Please select one or more batches from the dropdown.")
                return
            
            # Use working paths if available, otherwise use defaults (convert to strings)
            light_path = getattr(self, 'working_light_path', str(self.light_base_path))
            dark_path = getattr(self, 'working_dark_path', str(self.dark_base_path))
            
            # Clear existing folders
            self.light_folders.clear()
            self.dark_folders.clear()
            self.update_folder_list('light')
            self.update_folder_list('dark')
            
            # Get selected dates (if any) and parse the new format
            selected_date_options = [date_key for date_key, var in self.date_vars.items() if var.get()]
            
            # Parse selected dates into separate light and dark lists
            self.selected_light_dates = []
            self.selected_dark_dates = []
            selected_light_areas = set()  # Collect unique light areas from selections
            selected_dark_areas = set()   # Collect unique dark areas from selections
            
            if selected_date_options:
                if 'ALL' in selected_date_options:
                    date_filter_info = " (all dates)"
                    self.selected_light_dates = None  # No filtering
                    self.selected_dark_dates = None
                else:
                    # Parse the date selections and extract area values
                    for date_option in selected_date_options:
                        if date_option == 'ALL':
                            continue
                        
                        # Extract the base date from complex option keys
                        base_date = None
                        if '_both' in date_option:
                            base_date = date_option.split('_both')[0]
                        elif '_light' in date_option:
                            base_date = date_option.split('_light')[0] 
                        elif '_dark' in date_option:
                            base_date = date_option.split('_dark')[0]
                        else:
                            base_date = date_option  # Simple date key
                        
                        # Extract area values from the date option key
                        for batch_num in selected_batches:
                            batch_areas = self.batch_date_areas.get(batch_num, {})
                            date_areas = batch_areas.get(base_date, {})
                            
                            if '_both' in date_option:
                                # Date available for both light and dark
                                self.selected_light_dates.append(base_date)
                                self.selected_dark_dates.append(base_date)
                                selected_light_areas.update(date_areas.get('light', set()))
                                selected_dark_areas.update(date_areas.get('dark', set()))
                            elif '_light' in date_option:
                                # Date available for light only
                                self.selected_light_dates.append(base_date)
                                selected_light_areas.update(date_areas.get('light', set()))
                            elif '_dark' in date_option:
                                # Date available for dark only  
                                self.selected_dark_dates.append(base_date)
                                selected_dark_areas.update(date_areas.get('dark', set()))
                    
                    light_dates_info = f"Light: {', '.join(self.selected_light_dates) if self.selected_light_dates else 'none'}"
                    dark_dates_info = f"Dark: {', '.join(self.selected_dark_dates) if self.selected_dark_dates else 'none'}"
                    date_filter_info = f" ({light_dates_info}, {dark_dates_info})"
            else:
                # No dates selected - use all dates
                date_filter_info = " (all dates)"
                self.selected_light_dates = None
                self.selected_dark_dates = None
                selected_light_areas = set()
                selected_dark_areas = set()
            
            # Determine which area values to use for analysis
            light_area_for_analysis = None
            dark_area_for_analysis = None
            
            # Default area values
            default_light_area = 0.192
            default_dark_area = 0.6303
            
            if selected_light_areas:
                if len(selected_light_areas) == 1:
                    # Single light area - use it
                    light_area_for_analysis = list(selected_light_areas)[0]
                    print(f"Using selected Light area: {light_area_for_analysis} cm²")
                else:
                    # Multiple light areas - use the most common one (or first)
                    sorted_areas = sorted(selected_light_areas)
                    light_area_for_analysis = sorted_areas[0]
                    print(f"Multiple Light areas detected: {sorted_areas}")
                    print(f"Using first Light area: {light_area_for_analysis} cm²")
            else:
                light_area_for_analysis = default_light_area
                print(f"No Light area selected, using default: {light_area_for_analysis} cm²")
            
            if selected_dark_areas:
                if len(selected_dark_areas) == 1:
                    # Single dark area - use it
                    dark_area_for_analysis = list(selected_dark_areas)[0]
                    print(f"Using selected Dark area: {dark_area_for_analysis} cm²")
                else:
                    # Multiple dark areas - use the most common one (or first)
                    sorted_areas = sorted(selected_dark_areas)
                    dark_area_for_analysis = sorted_areas[0]
                    print(f"Multiple Dark areas detected: {sorted_areas}")
                    print(f"Using first Dark area: {dark_area_for_analysis} cm²")
            else:
                dark_area_for_analysis = default_dark_area
                print(f"No Dark area selected, using default: {dark_area_for_analysis} cm²")
            
            # Store these for use in analysis
            self.selected_light_area = light_area_for_analysis
            self.selected_dark_area = dark_area_for_analysis
            
            loaded_devices = []
            errors = []
            
            for batch_num in selected_batches:
                try:
                    print(f"Loading devices for batch {batch_num}{date_filter_info}...")
                    
                    # Find device paths with separate light and dark date filtering
                    light_device_paths = self.find_devices_for_batch_and_date(light_path, batch_num, self.selected_light_dates)
                    dark_device_paths = self.find_devices_for_batch_and_date(dark_path, batch_num, self.selected_dark_dates)
                    
                    # Device-priority matching logic - prioritize device ID matching
                    # Get all available device data for this batch (regardless of selected dates)
                    all_light_devices = self.find_all_device_data_for_batch(light_path, batch_num)
                    all_dark_devices = self.find_all_device_data_for_batch(dark_path, batch_num)
                    
                    # Get devices from selected dates (for prioritization)
                    selected_light_devices = set()
                    selected_dark_devices = set()
                    
                    # Extract device names from the date-filtered paths
                    for light_path_item in light_device_paths:
                        device_name = self.extract_device_name_from_path(light_path_item)
                        if device_name:
                            selected_light_devices.add(device_name)
                    
                    for dark_path_item in dark_device_paths:
                        device_name = self.extract_device_name_from_path(dark_path_item)
                        if device_name:
                            selected_dark_devices.add(device_name)
                    
                    # Create device pairs with smart matching
                    processed_pairs = set()
                    
                    # Strategy 1: Start with selected light devices, find ANY available dark data
                    for light_device in selected_light_devices:
                        if light_device in all_dark_devices and all_dark_devices[light_device]:
                            # Find the best light path (from selected dates)
                            best_light_path = None
                            for light_path_item in light_device_paths:
                                if self.extract_device_name_from_path(light_path_item) == light_device:
                                    best_light_path = light_path_item
                                    break
                            
                            # Find the best dark path (ANY available date)
                            best_dark_path = all_dark_devices[light_device][0]  # Use first available
                            
                            if best_light_path and best_dark_path:
                                pair_key = f"{light_device}_cross_date"
                                if pair_key not in processed_pairs:
                                    self.light_folders.append(best_light_path)
                                    self.dark_folders.append(best_dark_path)
                                    
                                    light_date = self.extract_date_from_path(best_light_path)
                                    dark_date = self.extract_date_from_path(best_dark_path)
                                    loaded_devices.append(f"{light_device} (L:{light_date}, D:{dark_date})")
                                    processed_pairs.add(pair_key)
                    
                    # Strategy 2: Start with selected dark devices, find ANY available light data (if not already paired)
                    for dark_device in selected_dark_devices:
                        pair_key = f"{dark_device}_cross_date"
                        if pair_key not in processed_pairs and dark_device in all_light_devices and all_light_devices[dark_device]:
                            # Find the best dark path (from selected dates)
                            best_dark_path = None
                            for dark_path_item in dark_device_paths:
                                if self.extract_device_name_from_path(dark_path_item) == dark_device:
                                    best_dark_path = dark_path_item
                                    break
                            
                            # Find the best light path (ANY available date)
                            best_light_path = all_light_devices[dark_device][0]  # Use first available
                            
                            if best_light_path and best_dark_path:
                                self.light_folders.append(best_light_path)
                                self.dark_folders.append(best_dark_path)
                                
                                light_date = self.extract_date_from_path(best_light_path)
                                dark_date = self.extract_date_from_path(best_dark_path)
                                loaded_devices.append(f"{dark_device} (L:{light_date}, D:{dark_date})")
                                processed_pairs.add(pair_key)
                            
                except Exception as e:
                    errors.append(f"Batch {batch_num}: {str(e)}")
                    print(f"Error processing batch {batch_num}: {e}")
            
            # Update the UI lists
            self.update_folder_list('light')
            self.update_folder_list('dark')
            
            # Update status and show results
            if loaded_devices:
                status_msg = f"Loaded {len(loaded_devices)} devices from {len(selected_batches)} batch(es)"
                self.batch_status_label.config(text=status_msg, fg='#28A745')
                
                # Prepare area information for display
                area_info = ""
                if self.selected_light_area or self.selected_dark_area:
                    light_area_str = f"{self.selected_light_area:.3f}" if self.selected_light_area else f"{default_light_area:.3f} (default)"
                    dark_area_str = f"{self.selected_dark_area:.3f}" if self.selected_dark_area else f"{default_dark_area:.3f} (default)"
                    area_info = f"\n\nSelected areas for analysis:\nLight: {light_area_str} cm²\nDark: {dark_area_str} cm²"
                
                # Show success message
                device_list = '\n'.join(loaded_devices[:15])  # Show first 15
                if len(loaded_devices) > 15:
                    device_list += f"\n... and {len(loaded_devices) - 15} more"
                
                messagebox.showinfo("Devices Loaded", 
                                  f"Successfully loaded {len(loaded_devices)} devices:\n\n{device_list}{area_info}")
                
                # Hide the dropdown after successful loading
                if self.batch_frame_open:
                    self.toggle_batch_dropdown()
                    
            else:
                self.batch_status_label.config(text="No devices found for selected batches", fg='#DC3545')
                messagebox.showwarning("No Devices", "No devices found for the selected batches.")
            
            if errors:
                error_msg = '\n'.join(errors[:5])  # Show first 5 errors
                if len(errors) > 5:
                    error_msg += f"\n... and {len(errors) - 5} more errors"
                messagebox.showwarning("Some Errors", f"Encountered errors:\n\n{error_msg}")
                
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load batches: {str(e)}")
            print(f"Error loading batches: {e}")

    def toggle_date_dropdown(self):
        """Toggle the visibility of the date selection list"""
        if self.date_frame_open:
            # Hide the date dropdown
            self.date_scroll_frame.pack_forget()
            self.date_dropdown_btn.config(text="📅 Select Date ▼")
            self.date_frame_open = False
        else:
            # Show the date dropdown - pack on right side, both can be open
            self.date_scroll_frame.pack(side='right', fill='both', expand=True, padx=(5, 0))
            self.date_dropdown_btn.config(text="📅 Select Date ▲")
            self.date_frame_open = True
            self.date_dropdown_btn.config(text="� Select Date ▲")
            self.date_frame_open = True

    def load_selected_dates(self):
        """This method has been removed - functionality moved to load_selected_batches"""
        pass

    def find_devices_for_batch(self, base_path, batch_num):
        """Find all device folders for a specific batch number"""
        devices = []
        try:
            if not os.path.exists(base_path):
                return devices
                
            for folder_name in os.listdir(base_path):
                folder_path = os.path.join(base_path, folder_name)
                if os.path.isdir(folder_path):
                    detected_batch = self.detect_batch_number(folder_name)
                    if detected_batch == batch_num:
                        devices.append(folder_name)
            
            return sorted(devices)
        except Exception as e:
            print(f"Error finding devices for batch {batch_num}: {e}")
            return devices
    
    def find_all_device_data_for_batch(self, base_path, batch_num):
        """Find all available device data paths for a batch, regardless of date"""
        device_data = {}  # {device_id: [list of available date paths]}
        try:
            if not os.path.exists(base_path):
                return device_data
                
            # First find all device folders for this batch
            devices = self.find_devices_for_batch(base_path, batch_num)
            
            for device in devices:
                device_path = os.path.join(base_path, device)
                device_data[device] = []
                
                if os.path.exists(device_path) and os.path.isdir(device_path):
                    # Look for date subdirectories
                    for item in os.listdir(device_path):
                        item_path = os.path.join(device_path, item)
                        if os.path.isdir(item_path):
                            if self.is_date_folder(item):
                                # This is a date folder, check if it has data
                                if self.has_data_files(item_path):
                                    device_data[device].append(item_path)
                            else:
                                # Check if device folder itself has data files (no date subfolders)
                                if self.has_data_files(device_path):
                                    device_data[device].append(device_path)
                                break  # Only check once for device-level data
                                
            return device_data
                        
        except Exception as e:
            print(f"Error finding all device data for batch {batch_num}: {e}")
            return device_data

    def find_devices_for_batch_and_date(self, base_path, batch_num, selected_dates=None):
        """Find all device data paths for a specific batch number, optionally filtered by dates"""
        device_paths = []
        try:
            if not os.path.exists(base_path):
                return device_paths
                
            # First find all device folders for this batch
            devices = self.find_devices_for_batch(base_path, batch_num)
            
            for device in devices:
                device_path = os.path.join(base_path, device)
                
                if selected_dates is None or 'ALL' in selected_dates:
                    # No date filtering - add the device folder directly
                    device_paths.append(device_path)
                else:
                    # Date filtering enabled - look for data in date subdirectories
                    for date_folder in selected_dates:
                        if date_folder == 'ALL':
                            continue
                        date_path = os.path.join(device_path, date_folder)
                        if os.path.exists(date_path) and os.path.isdir(date_path):
                            # Check if this date folder contains data files
                            has_data = self.has_data_files(date_path)
                            if has_data:
                                device_paths.append(date_path)
                        
            return device_paths
        except Exception as e:
            print(f"Error finding devices for batch {batch_num} with date filter: {e}")
            return device_paths
    
    def has_data_files(self, folder_path):
        """Check if a folder contains data files (CSV files)"""
        try:
            for file_name in os.listdir(folder_path):
                if file_name.lower().endswith('.csv'):
                    return True
            return False
        except:
            return False
    
    def extract_device_info_from_path(self, path):
        """Extract device and date information from a path for matching light/dark pairs"""
        try:
            # Convert path to string and normalize separators
            path_str = str(path).replace('\\', '/')
            path_parts = path_str.split('/')
            
            # Find device identifier (like #B25-44-S001-A1)
            device_name = None
            date_part = None
            
            for part in reversed(path_parts):
                # Check if this part looks like a device identifier
                if self.detect_batch_number(part):
                    device_name = part
                    break
            
            # Check if path contains a date folder
            for part in path_parts:
                if self.is_date_folder(part):
                    date_part = part
                    break
            
            # Create unique identifier combining device and date
            if device_name:
                if date_part:
                    return f"{device_name}_{date_part}"
                else:
                    return device_name
            else:
                # Fallback: use the last directory name
                return os.path.basename(path_str)
                
        except Exception as e:
            print(f"Error extracting device info from path {path}: {e}")
            return str(path)

    def extract_device_name_from_path(self, path):
        """Extract just the device name from a path (e.g., #B25-45-S004-B3)"""
        try:
            path_str = str(path).replace('\\', '/')
            path_parts = path_str.split('/')
            
            # Find device identifier (like #B25-44-S001-A1)
            for part in reversed(path_parts):
                if self.detect_batch_number(part):
                    return part
            
            # Fallback: return empty string if no device found
            return ""
            
        except Exception as e:
            print(f"Error extracting device name from path {path}: {e}")
            return ""
    
    def extract_date_from_path(self, path):
        """Extract the date from a path (e.g., 2025-08-28)"""
        try:
            path_str = str(path).replace('\\', '/')
            path_parts = path_str.split('/')
            
            # Find date folder
            for part in path_parts:
                if self.is_date_folder(part):
                    return part
            
            # If no date folder found, return "no_date" to indicate device-level data
            return "no_date"
            
        except Exception as e:
            print(f"Error extracting date from path {path}: {e}")
            return "no_date"

    def detect_device_id(self, root):
        """Extract device ID from path"""
        import re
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
    
    def detect_pixel_from_filename(self, fname, idx):
        """Extract pixel label from filename with improved pattern matching"""
        import re
        
        # Enhanced regex patterns for pixel detection
        patterns = [
            r"\b([abcd])(?:-rev)?\b",           # Standard: ...a.csv, ...b-rev.csv
            r"pixel[\s_-]*([abcd])\b",          # With pixel prefix: pixel_a.csv, pixel-b.csv
            r"([abcd])[\s_-]*pixel\b",          # With pixel suffix: a_pixel.csv, b-pixel.csv
            r"_([abcd])_",                      # Surrounded by underscores: ..._a_...
            r"-([abcd])-",                      # Surrounded by dashes: ...-a-...
            r"([abcd])\d*\.csv$",               # At end before extension: ...a.csv, ...a1.csv
        ]
        
        pixel_labels = ["a", "b", "c", "d"]
        
        # Try each pattern
        for pattern in patterns:
            pixel_re = re.compile(pattern, re.IGNORECASE)
            match = pixel_re.search(fname)
            if match:
                detected_pixel = match.group(1).lower()
                if detected_pixel in pixel_labels:
                    self.log_message(f"🎯 Detected pixel '{detected_pixel}' from filename: {fname}")
                    return detected_pixel
        
        # Fallback to index-based assignment
        fallback_pixel = pixel_labels[idx % 4]
        self.log_message(f"⚠️ No pixel pattern found in '{fname}', using fallback: {fallback_pixel} (index {idx})")
        return fallback_pixel
    
    def safe_timestamp_from_name(self, path):
        """Extract timestamp from filename"""
        import re
        from datetime import datetime
        name = os.path.basename(path)
        TIMESTAMP_RE = re.compile(r"(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})")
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
    
    def find_column(self, df, base_names, suffix=""):
        """Find column name with optional suffix"""
        for b in base_names:
            t = b + suffix
            if t in df.columns:
                return t
        return None
    
    def smart_csv_file_selection(self, csv_files, folder_path, max_files=4):
        """Smart CSV file selection - prioritize latest files with complete JV sweep data"""
        if not csv_files:
            return []
        
        # Get file info with timestamps and analyze content
        file_info = []
        for fname in csv_files:
            fpath = os.path.join(folder_path, fname)
            try:
                # Get file timestamp (modification time or from filename)
                file_timestamp = self.safe_timestamp_from_name(fpath)
                if file_timestamp is None:
                    try:
                        file_timestamp = datetime.fromtimestamp(os.path.getmtime(fpath))
                    except:
                        file_timestamp = datetime.min
                
                # Get file size
                file_size = os.path.getsize(fpath)
                
                # Quick analysis of file content
                df = pd.read_csv(fpath)
                row_count = len(df)
                col_count = len(df.columns)
                has_reverse = any('.1' in col for col in df.columns)
                
                # Calculate quality score (for tie-breaking)
                # Prefer: larger files (primary), more rows, reverse sweeps, more columns
                quality_score = (
                    file_size / 100 +   # File size in bytes / 100 (weighted heavily)
                    row_count * 5 +     # Row count (moderate weight)
                    (200 if has_reverse else 0) +  # Bonus for reverse sweep
                    col_count * 2       # Column count (light weight)
                )
                
                file_info.append({
                    'name': fname,
                    'path': fpath,
                    'timestamp': file_timestamp,
                    'size': file_size,
                    'rows': row_count,
                    'cols': col_count,
                    'has_reverse': has_reverse,
                    'quality_score': quality_score
                })
                
            except Exception as e:
                # If can't analyze, use minimum timestamp and low score
                try:
                    file_timestamp = datetime.fromtimestamp(os.path.getmtime(fpath))
                except:
                    file_timestamp = datetime.min
                    
                file_info.append({
                    'name': fname,
                    'path': fpath,
                    'timestamp': file_timestamp,
                    'size': 0,
                    'rows': 0,
                    'cols': 0,
                    'has_reverse': False,
                    'quality_score': 0
                })
        
        # Sort by file size (largest first), then by timestamp (newest first), then by quality score
        file_info.sort(key=lambda x: (-x['size'], -x['timestamp'].timestamp(), -x['quality_score']))
        
        # Log the selection process
        self.log_message(f"📊 Smart file selection from {len(csv_files)} files (prioritizing: largest size → latest time → quality):")
        for i, info in enumerate(file_info[:max_files]):
            size_kb = info['size'] / 1024
            ts_str = info['timestamp'].strftime('%Y-%m-%d %H:%M:%S') if info['timestamp'] != datetime.min else 'Unknown'
            self.log_message(f"   ✅ {i+1}. {info['name']} ({size_kb:.1f}KB, {ts_str}, {info['rows']}x{info['cols']}, reverse={info['has_reverse']})")
        
        if len(file_info) > max_files:
            skipped_files = file_info[max_files:]
            self.log_message(f"   ⏭️  Skipped {len(skipped_files)} older files:")
            for info in skipped_files[:3]:  # Show first 3 skipped files
                ts_str = info['timestamp'].strftime('%Y-%m-%d %H:%M:%S') if info['timestamp'] != datetime.min else 'Unknown'
                self.log_message(f"      - {info['name']} ({ts_str})")
            if len(skipped_files) > 3:
                self.log_message(f"      - ... and {len(skipped_files) - 3} more")
        
        # Return the best files (paths, not just names)
        selected_files = [info['path'] for info in file_info[:max_files]]
        return selected_files

    def normalize_two_sweeps(self, df_raw, mode, area_cm2):
        """Build per-sweep dataframes from raw data"""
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
        v_f  = self.find_column(df_raw, v_bases, "")
        iA_f = self.find_column(df_raw, iA_bases, "")
        im_f = self.find_column(df_raw, im_bases, "")
        iu_f = self.find_column(df_raw, iu_bases, "")
        j_f  = self.find_column(df_raw, j_bases, "")
        
        v_r  = self.find_column(df_raw, v_bases, ".1")
        iA_r = self.find_column(df_raw, iA_bases, ".1")
        im_r = self.find_column(df_raw, im_bases, ".1")
        iu_r = self.find_column(df_raw, iu_bases, ".1")
        j_r  = self.find_column(df_raw, j_bases, ".1")
        
        def make_df(v_col, iA_col, imA_col, iuA_col, j_col, sweep_name):
            if v_col is None:
                self.log_message(f"❌ {sweep_name}: No voltage column found")
                return None
            
            # Convert voltage with robust error handling
            try:
                v = pd.to_numeric(df_raw[v_col], errors='coerce')
                valid_v_count = v.notna().sum()
                if valid_v_count == 0:
                    self.log_message(f"⚠️ No valid voltage values in {sweep_name}")
                    return None
            except Exception as e:
                self.log_message(f"❌ Voltage conversion error in {sweep_name}: {e}")
                return None
            
            # Prefer CURRENT columns for fits; fall back to J if needed
            I_mA = None
            current_source = "none"
            
            if iA_col is not None:
                try:
                    I_mA = pd.to_numeric(df_raw[iA_col], errors='coerce') * 1000.0  # A -> mA
                    current_source = f"Current(A):{iA_col}"
                except Exception as e:
                    self.log_message(f"⚠️ Error converting current (A) in {sweep_name}: {e}")
                    
            if I_mA is None and imA_col is not None:
                try:
                    I_mA = pd.to_numeric(df_raw[imA_col], errors='coerce')  # mA
                    current_source = f"Current(mA):{imA_col}"
                except Exception as e:
                    self.log_message(f"⚠️ Error converting current (mA) in {sweep_name}: {e}")
                    
            if I_mA is None and iuA_col is not None:
                try:
                    I_mA = pd.to_numeric(df_raw[iuA_col], errors='coerce') / 1000.0  # µA -> mA
                    current_source = f"Current(µA):{iuA_col}"
                except Exception as e:
                    self.log_message(f"⚠️ Error converting current (µA) in {sweep_name}: {e}")
                    
            if I_mA is None and j_col is not None:
                try:
                    j_val = pd.to_numeric(df_raw[j_col], errors='coerce')
                    I_mA = j_val * area_cm2  # mA/cm² * cm² -> mA
                    current_source = f"CurrentDensity:{j_col}"
                except Exception as e:
                    self.log_message(f"⚠️ Error converting current density in {sweep_name}: {e}")
            
            if I_mA is None:
                self.log_message(f"❌ No valid current data found in {sweep_name}")
                return None
            
            # Check current data quality
            valid_i_count = I_mA.notna().sum()
            if valid_i_count == 0:
                self.log_message(f"⚠️ No valid current values in {sweep_name}")
                return None
            
            # Create dataframe and remove invalid data
            df = pd.DataFrame({"Voltage": v, "I_mA": I_mA})
            initial_count = len(df)
            df = df.dropna()
            final_count = len(df)
            
            if df.empty:
                self.log_message(f"❌ No valid data points in {sweep_name} after removing NaN values")
                return None
            
            if final_count < initial_count:
                dropped_count = initial_count - final_count
                self.log_message(f"⚠️ Dropped {dropped_count}/{initial_count} invalid data points in {sweep_name}")
            
            # Log data ranges for validation
            v_range = [df["Voltage"].min(), df["Voltage"].max()]
            i_range = [df["I_mA"].min(), df["I_mA"].max()]
            self.log_message(f"📊 {sweep_name} data: {final_count} points, V:[{v_range[0]:.3f}, {v_range[1]:.3f}]V, I:[{i_range[0]:.3e}, {i_range[1]:.3e}]mA, Source:{current_source}")
            
            # Ensure current density exists for plotting:
            # - Use CSV J column when available, BUT check if it was calculated with correct area
            # - Otherwise compute J = I_mA / area_cm2
            try:
                if j_col is not None:
                    csv_j = pd.to_numeric(df_raw[j_col], errors='coerce')
                    df["J_mAcm2"] = csv_j
                    
                    # For ALL measurements, check if CSV J was calculated with wrong area
                    if I_mA is not None:
                        # Calculate what area was used in CSV: area = I_mA / J_mAcm2
                        non_zero_mask = (csv_j != 0) & np.isfinite(csv_j) & np.isfinite(I_mA)
                        if non_zero_mask.sum() > 0:
                            # Use median of multiple data points to estimate CSV area (more robust)
                            valid_indices = non_zero_mask[non_zero_mask].index[:10]  # Use up to 10 points
                            areas_estimated = []
                            for idx in valid_indices:
                                if abs(csv_j.iloc[idx]) > 1e-6:  # Avoid near-zero values
                                    estimated_area = abs(I_mA.iloc[idx] / csv_j.iloc[idx])
                                    if 0.05 < estimated_area < 5.0:  # Reasonable area range
                                        areas_estimated.append(estimated_area)
                            
                            if areas_estimated:
                                estimated_csv_area = np.median(areas_estimated)
                                expected_area = float(area_cm2)
                                area_diff = abs(estimated_csv_area - expected_area)
                                
                                # If significant area mismatch, recalculate with correct area
                                if area_diff > 0.01:  # More than 0.01 cm² difference
                                    self.log_message(f"🔧 {mode} {sweep_name}: CSV J used area {estimated_csv_area:.3f} cm², recalculating with {expected_area:.3f} cm²")
                                    df["J_mAcm2"] = I_mA / expected_area
                                else:
                                    self.log_message(f"✅ {mode} {sweep_name}: CSV J area matches expected ({estimated_csv_area:.3f} ≈ {expected_area:.3f} cm²)")
                            else:
                                self.log_message(f"⚠️ {mode} {sweep_name}: Could not validate CSV J area, using CSV values")
                else:
                    # Compute from current and area (avoid divide-by-zero)
                    area_val = float(area_cm2) if area_cm2 else np.nan
                    df["J_mAcm2"] = df["I_mA"].astype(float) / area_val
                    self.log_message(f"📊 {mode} {sweep_name}: Computed J from I and area ({area_val:.3f} cm²)")
                    
                # Debug: Log current density calculation details
                if len(df) > 0:
                    j_range = f"[{df['J_mAcm2'].min():.3f}, {df['J_mAcm2'].max():.3f}]"
                    self.log_message(f"🔍 DEBUG {sweep_name} {mode}: J_col={j_col is not None}, area={area_cm2}, J_range={j_range} mA/cm²")
                    
            except Exception as e:
                self.log_message(f"❌ Error in J calculation for {mode} {sweep_name}: {e}")
                # As a last resort, leave J missing; plotting code will guard
                pass
            
            df["sweep"] = sweep_name
            df["mode"]  = mode
            return df
        
        fwd = make_df(v_f, iA_f, im_f, iu_f, j_f, "Fwd")
        rev = make_df(v_r, iA_r, im_r, iu_r, j_r, "Rev")
        if fwd is not None: out.append(fwd)
        if rev is not None: out.append(rev)
        
        if not out:
            self.log_message(f"❌ No valid sweeps found - columns: V={v_f}, IA={iA_f}, ImA={im_f}, IuA={iu_f}, J={j_f}")
            self.log_message(f"   Reverse columns: V.1={v_r}, IA.1={iA_r}, ImA.1={im_r}, IuA.1={iu_r}, J.1={j_r}")
        
        return out
    
    def load_measurements(self, base_path, mode):
        """Load and process CSV measurements"""
        # Default (fallback) areas
        default_light_area = 0.192    # shadow-mask area (LIGHT JV)
        default_dark_area  = 0.6303   # full device area (DARK JV)
        
        # Use selected area values if available, otherwise use defaults
        if mode == "Light":
            area_for_mode = getattr(self, 'selected_light_area', None) or default_light_area
        else:
            area_for_mode = getattr(self, 'selected_dark_area', None) or default_dark_area
        
        print(f"Using area for {mode} measurements: {area_for_mode} cm²")
        
        # Debug: Log what areas are actually being used
        if mode == "Dark":
            self.log_message(f"🔍 DEBUG Dark Mode - selected_dark_area: {getattr(self, 'selected_dark_area', 'None')}, default_dark_area: {default_dark_area}, final area_for_mode: {area_for_mode}")
        elif mode == "Light":
            self.log_message(f"🔍 DEBUG Light Mode - selected_light_area: {getattr(self, 'selected_light_area', 'None')}, default_light_area: {default_light_area}, final area_for_mode: {area_for_mode}")

        # Helper to resolve a candidate date folder given any starting path
        def resolve_date_folder(p: Path):
            try:
                if p.name.lower() == 'data':  # .../date/data → date folder is parent
                    return p.parent
                # If this folder itself contains a 'data' subfolder treat current as date folder
                if (p / 'data').is_dir():
                    return p
                return p  # fallback
            except Exception:
                return p

        # Attempt early area detection for the "direct CSV in base directory" case
        date_folder_for_base = resolve_date_folder(base_path)
        detected_area_base = self.detect_cell_area_from_results(date_folder_for_base)
        if self.use_detected_areas.get() and detected_area_base is not None:
            area_for_mode = detected_area_base
            # Store under device id once we can derive it later (done per root walk)
        elif self.use_detected_areas.get():
            if mode == 'Light':
                self.log_message(f"INFO:️ No detected area in {date_folder_for_base}, using default {area_for_mode} cm² for {mode}.")
        

        rows = []
        processed_devices = set()  # Track processed devices for limiting
        total_files_found = 0
        total_files_processed = 0
        failed_files = 0
        no_voltage_files = 0
        no_sweeps_files = 0
        
        self.log_message(f"DEBUG: Starting data loading for {mode} mode from: {base_path}")
        self.log_message(f"DEBUG: Using area: {area_for_mode} cm² for {mode} measurements")
        
        # Method 1: Look for CSV files directly in the base directory
        if base_path.is_dir():
            self.log_message(f"DEBUG: Checking for CSV files directly in: {base_path}")
            try:
                direct_csvs = [f for f in os.listdir(base_path) if f.lower().endswith(".csv")]
                total_files_found += len(direct_csvs)
                self.log_message(f"DEBUG: Found {len(direct_csvs)} CSV files directly in {base_path}")
                if direct_csvs:
                    self.log_message(f"DEBUG: CSV files found: {direct_csvs[:5]}")  # Show first 5 files
                    self.log_message(f"Found {len(direct_csvs)} CSV files in {base_path}")
                    direct_csvs.sort()
                    
                    # SMART FILE SELECTION - prioritize latest complete files
                    if len(direct_csvs) > 4:
                        original_count = len(direct_csvs)
                        selected_paths = self.smart_csv_file_selection(direct_csvs, str(base_path), 4)
                        self.log_message(f"📊 Smart selection: {original_count} → {len(selected_paths)} files")
                    else:
                        # Still use smart selection even if ≤4 files to get best quality
                        selected_paths = self.smart_csv_file_selection(direct_csvs, str(base_path), 4)
                    
                    for idx, fpath in enumerate(selected_paths):
                        fname = os.path.basename(fpath)
                        fpath = Path(fpath)
                        total_files_processed += 1
                        try:
                            raw = pd.read_csv(fpath)
                            self.log_message(f"📄 Reading {fname}: {len(raw)} rows, {len(raw.columns)} columns")
                            self.log_message(f"   Columns: {list(raw.columns)}")
                            has_voltage = any(("voltage" in c.lower()) or (c.strip().lower() in ["v","voltage","voltage (v)","v (v)"]) for c in raw.columns)
                            if not has_voltage:
                                no_voltage_files += 1
                                self.log_message(f"⚠️ SKIPPED {fname}: No voltage column found")
                                continue
                            sweeps = self.normalize_two_sweeps(raw, mode, area_for_mode)
                            if not sweeps:
                                no_sweeps_files += 1
                                self.log_message(f"⚠️ SKIPPED {fname}: No valid sweeps returned")
                                continue
                            
                            device_id = self.detect_device_id(str(base_path))
                            pixel_id  = self.detect_pixel_from_filename(fname, idx)
                            ts        = self.safe_timestamp_from_name(str(fpath))
                            self.log_message(f"📄 Processing file: {fname} → Device: {device_id}, Pixel: {pixel_id}")
                            for df in sweeps:
                                df2 = df.copy()
                                df2["device_id"]   = device_id
                                df2["pixel_id"]    = pixel_id
                                df2["source_file"] = str(fpath)
                                df2["timestamp"]   = ts
                                # Prepare current density list with fallback if needed
                                if "J_mAcm2" in df2.columns:
                                    j_list = df2["J_mAcm2"].tolist()
                                else:
                                    try:
                                        j_list = (df2["I_mA"].astype(float) / (area_for_mode if area_for_mode else np.nan)).tolist()
                                    except Exception:
                                        j_list = [None]*len(df2)

                                rows.append({
                                    "device": device_id,
                                    "pixel": pixel_id,
                                    "mode": mode.lower(),
                                    "sweep": df2["sweep"].iloc[0],
                                    "timestamp": ts,
                                    "voltage": df2["Voltage"].tolist(),
                                    "current": (df2["I_mA"].values / 1000.0).tolist(),  # Convert mA to A for compatibility
                                    "current_density": j_list,
                                    "source_file": str(fpath)
                                })
                        except Exception as e:
                            failed_files += 1
                            self.log_message(f"❌ FAILED to read {fname}: {e}")
            except Exception as e:
                self.log_message(f"❌ Error accessing directory {base_path}: {e}")
        
        # Method 2: Look for CSV files in "data" subfolders with station-specific logic
        device_folders = []
        selected_station = self.selected_station.get()  # Get the selected station (ls or sunbrick)
        
        for root, _, files in os.walk(base_path):
            if Path(root).name.lower() == "data":
                # Check if station-specific subfolders exist (ls or sunbrick)
                station_path = Path(root) / selected_station
                if station_path.exists() and station_path.is_dir():
                    # Use the station-specific subfolder instead of the data folder
                    device_folders.append(str(station_path))
                    self.log_message(f"📁 Found station data: {station_path}")
                else:
                    # Fallback to original data folder if station subfolder doesn't exist
                    device_folders.append(root)
                    self.log_message(f"⚠️ Station subfolder not found, using data folder: {root}")
        
        # Sort device folders to ensure consistent ordering
        device_folders.sort()
        
        for root in device_folders:
            device_id = self.detect_device_id(root)
            # Determine date folder (parent of 'data') and attempt detection per device/date
            date_folder = Path(root).parent if Path(root).name.lower() == 'data' else Path(root)
            detected_area = None
            if self.use_detected_areas.get():
                detected_area = self.detect_cell_area_from_results(date_folder)
                if detected_area is not None:
                    # Initialize storage dict for device
                    if device_id not in self.detected_cell_areas:
                        self.detected_cell_areas[device_id] = {'light': None, 'dark': None}
                    mode_key = 'light' if mode.lower() == 'light' else 'dark'
                    # Only overwrite if not already stored (prefer first occurrence)
                    if self.detected_cell_areas[device_id].get(mode_key) is None:
                        self.detected_cell_areas[device_id][mode_key] = detected_area
                    # Use detected area for this device's conversions
                    area_for_mode = detected_area
                else:
                    # If not detected and nothing stored yet, keep defaults but record None
                    if device_id not in self.detected_cell_areas:
                        self.detected_cell_areas[device_id] = {'light': None, 'dark': None}
            
            
            _, _, files = next(os.walk(root))
            csvs = [f for f in files if f.lower().endswith(".csv")]
            if csvs:
                self.log_message(f"📁 Found {len(csvs)} CSV files in data folder: {root}")
            csvs.sort()
            
            # SMART FILE SELECTION - prioritize complete files
            if len(csvs) > 4:
                original_count = len(csvs)
                selected_paths = self.smart_csv_file_selection(csvs, root, 4)
                self.log_message(f"📊 Smart selection from {root}: {original_count} → {len(selected_paths)} files")
            else:
                # Still use smart selection even if ≤4 files to get best quality
                selected_paths = self.smart_csv_file_selection(csvs, root, 4)
            
            for idx, fpath in enumerate(selected_paths):
                fname = os.path.basename(fpath)
                try:
                    raw = pd.read_csv(fpath)
                    self.log_message(f"📄 Reading {fname}: {len(raw)} rows, {len(raw.columns)} columns")
                    self.log_message(f"   Columns: {list(raw.columns)}")
                    has_voltage = any(("voltage" in c.lower()) or (c.strip().lower() in ["v","voltage","voltage (v)","v (v)"]) for c in raw.columns)
                    if not has_voltage:
                        no_voltage_files += 1
                        self.log_message(f"⚠️ SKIPPED {fname}: No voltage column found")
                        continue
                    # If a results area was detected for this device/date, update area_for_mode before processing each file
                    current_area = area_for_mode
                    sweeps = self.normalize_two_sweeps(raw, mode, current_area)
                    if not sweeps:
                        no_sweeps_files += 1
                        self.log_message(f"⚠️ SKIPPED {fname}: No valid sweeps returned")
                        continue
                    
                    device_id = self.detect_device_id(root)
                    pixel_id  = self.detect_pixel_from_filename(fname, idx)
                    ts        = self.safe_timestamp_from_name(fpath)
                    self.log_message(f"📄 Processing file: {fname} → Device: {device_id}, Pixel: {pixel_id}")
                    for df in sweeps:
                        df2 = df.copy()
                        df2["device_id"]   = device_id
                        df2["pixel_id"]    = pixel_id
                        df2["source_file"] = fpath
                        df2["timestamp"]   = ts
                        # Prepare current density list with fallback if needed
                        if "J_mAcm2" in df2.columns:
                            j_list = df2["J_mAcm2"].tolist()
                        else:
                            try:
                                j_list = (df2["I_mA"].astype(float) / (area_for_mode if area_for_mode else np.nan)).tolist()
                            except Exception:
                                j_list = [None]*len(df2)

                        rows.append({
                            "device": device_id,
                            "pixel": pixel_id,
                            "mode": mode.lower(),
                            "sweep": df2["sweep"].iloc[0],
                            "timestamp": ts,
                            "voltage": df2["Voltage"].tolist(),
                            "current": (df2["I_mA"].values / 1000.0).tolist(),  # Convert mA to A for compatibility
                            "current_density": j_list,
                            "source_file": fpath
                        })
                except Exception as e:
                    failed_files += 1
                    self.log_message(f"❌ FAILED to read {fname}: {e}")
        
        # Final summary of data loading
        unique_devices = len(set(row['device'] for row in rows if 'device' in row))
        unique_pixels = len(set((row['device'], row['pixel']) for row in rows if 'device' in row and 'pixel' in row))
        self.log_message(f"📊 {mode} data loading summary:")
        self.log_message(f"   📁 Files found: {total_files_found}")
        self.log_message(f"   📄 Files processed: {total_files_processed}")
        self.log_message(f"   ❌ Files failed: {failed_files}")
        self.log_message(f"   ⚠️ Files skipped (no voltage): {no_voltage_files}")
        self.log_message(f"   ⚠️ Files skipped (no sweeps): {no_sweeps_files}")
        self.log_message(f"   📦 Measurements loaded: {len(rows)}")
        self.log_message(f"   🏷️ Unique devices: {unique_devices}")
        self.log_message(f"   🔹 Unique device-pixel combinations: {unique_pixels}")
        
        if len(rows) > 0:
            # Show sample of what was loaded
            sample_row = rows[0]
            sample_device = sample_row.get('device', 'Unknown')
            sample_pixel = sample_row.get('pixel', 'Unknown')
            self.log_message(f"   📝 Sample data: Device={sample_device}, Pixel={sample_pixel}")
            
            # Show all unique device-pixel combinations found
            device_pixels = set((row['device'], row['pixel']) for row in rows if 'device' in row and 'pixel' in row)
            sorted_device_pixels = sorted(device_pixels)
            self.log_message(f"   🔍 All device-pixel combinations found:")
            for device, pixel in sorted_device_pixels[:10]:  # Show first 10
                self.log_message(f"      - {device}, pixel {pixel}")
            if len(sorted_device_pixels) > 10:
                self.log_message(f"      - ... and {len(sorted_device_pixels) - 10} more")
        else:
            self.log_message(f"   ⚠️ NO DATA LOADED - check file structure and content")
        
        return rows

    def detect_cell_area_from_results(self, date_folder: Path):
        """Attempt to detect cell area from a '*results*.csv' file inside a date folder.
        Expected pattern: '{date} {device} results.csv' containing 'Cell Area (cm2)' or 'Total Area (cm2)' column.
        Returns float or None.
        """
        try:
            if not date_folder or not date_folder.is_dir():
                return None
            candidates = [f for f in date_folder.glob("*results*.csv") if f.is_file()]
            if not candidates:
                return None
            # Strategies: different separators, python engine autodetect, semicolon, tab
            parse_variants = [
                {},
                {"engine": "python", "sep": None},
                {"sep": ";"},
                {"sep": "\t"}
            ]
            header_targets = {
                "cell area (cm2)", "cell area (cm^2)", "cell area cm2", "cell area cm^2",
                "total area (cm2)", "total area (cm^2)", "total area cm2", "total area cm^2",
                "area (cm2)", "area (cm^2)", "device area (cm2)", "device area (cm^2)"
            }
            for csv_path in candidates:
                raw_text = None
                for params in parse_variants:
                    try:
                        df_res = pd.read_csv(csv_path, nrows=250, **params)
                    except Exception:
                        continue
                    if df_res.empty:
                        continue
                    normalized = {col: re.sub(r"\s+", " ", str(col).strip().lower()) for col in df_res.columns}
                    matched = [orig for orig, norm in normalized.items() if norm in header_targets]
                    if not matched:
                        for orig, norm in normalized.items():
                            if 'area' in norm and 'cm' in norm:
                                matched.append(orig)
                    # Column-based extraction
                    for col in matched:
                        series = pd.to_numeric(df_res[col], errors='coerce')
                        if series.notna().any():
                            # Replace decimal commas if present as strings
                            if series.dtype == object:
                                series = pd.to_numeric(series.str.replace(',', '.'), errors='coerce')
                        series = series.dropna()
                        # Filter plausible area values (0 < area < 20 cm2)
                        series = series[(series > 0) & (series < 20)]
                        if not series.empty:
                            val = float(series.iloc[0])
                            return val
                    # Heuristic: single-column file listing a single numeric value
                    if df_res.shape[1] == 1:
                        ser = pd.to_numeric(df_res.iloc[:,0], errors='coerce')
                        ser = ser.dropna()
                        candidates_vals = [v for v in ser.tolist() if 0 < v < 20]
                        if candidates_vals:
                            return float(candidates_vals[0])
                # Regex fallback on raw text
                try:
                    if raw_text is None:
                        raw_text = csv_path.read_text(encoding='utf-8', errors='ignore')[:12000]
                    # Uniform decimal delimiter
                    text_norm = raw_text.replace(',', '.')
                    # Patterns: 'Cell Area (cm2) 0.192', 'Total Area (cm2) 0.192', 'cell area: 0.192', 'Area (cm^2)=0.6303'
                    m = re.search(r"(?:cell|total)\s*area[^0-9\n\r]*([0-9]*\.?[0-9]+)", text_norm, re.IGNORECASE)
                    if not m:
                        m = re.search(r"area\s*\(cm\^?2\)[^0-9\n\r]*([0-9]*\.?[0-9]+)", text_norm, re.IGNORECASE)
                    if m:
                        val = float(m.group(1))
                        if 0 < val < 20:
                            return val
                except Exception:
                    pass
            return None
        except Exception:
            return None
    
    def load_light_jv_data(self, base_path):
        """Load light JV measurements"""
        return self.load_measurements(base_path, "Light")
    
    def load_dark_jv_data(self, base_path):
        """Load dark JV measurements"""
        return self.load_measurements(base_path, "Dark")
    
    def compute_Rsh_symmetric(self, df_mode, area_cm2, direction, voc_ref):
        """
        Linear I–V fit near 0 V. Uses I (A) for the fit and reports Ω and Ω·cm².
        Dark shunt uses fixed ±RSH_V_WINDOW_FALLBACK; Light can use ±0.1|Voc|.
        Enhanced with fallback strategies for better success rate.
        """
        RSH_V_WINDOW_FALLBACK = 0.10   # used for DARK shunt; fallback for LIGHT if no Voc
        
        if df_mode is None or df_mode.empty:
            return {}
        d = df_mode.copy()
        d["I"] = d["I_mA"] / 1000.0
     
        vwin = 0.1*abs(voc_ref) if (voc_ref is not None and abs(voc_ref) > 0) else RSH_V_WINDOW_FALLBACK
        
        # Primary voltage window selection
        if direction == "forward":
            sel = d[(d["Voltage"] >= 0) & (d["Voltage"] <= vwin)]
        elif direction == "reverse":
            sel = d[(d["Voltage"] >= -vwin) & (d["Voltage"] <= 0)]
        else:
            return {}
     
        sel = sel.drop_duplicates(subset=["Voltage"])
        sel = sel.iloc[(sel["Voltage"].abs()).argsort()[:15]]  # Increased from 10 to 15 points
        
        # Enhanced fallback strategy
        if len(sel) < 3:  # Reduced minimum from 4 to 3
            # Fallback 1: Try larger voltage window
            vwin_fallback = vwin * 2.0
            if direction == "forward":
                sel = d[(d["Voltage"] >= 0) & (d["Voltage"] <= vwin_fallback)]
            elif direction == "reverse":
                sel = d[(d["Voltage"] >= -vwin_fallback) & (d["Voltage"] <= 0)]
            
            sel = sel.drop_duplicates(subset=["Voltage"])
            sel = sel.iloc[(sel["Voltage"].abs()).argsort()[:15]]
            
            if len(sel) < 3:
                # Fallback 2: Take closest points to 0V regardless of voltage window
                if direction == "forward":
                    sel = d[d["Voltage"] >= 0]
                elif direction == "reverse":
                    sel = d[d["Voltage"] <= 0]
                
                sel = sel.drop_duplicates(subset=["Voltage"])
                sel = sel.iloc[(sel["Voltage"].abs()).argsort()[:max(3, min(10, len(sel)))]]
        
        if len(sel) < 2:  # Need at least 2 points for linear regression
            return {}
     
        try:
            slope, intercept, r_value, p_value, std_err = linregress(sel["Voltage"].values, sel["I"].values)
            out = {
                "n_Rsh": len(sel), 
                "Rsh_fit_slope": slope, 
                "Rsh_fit_intercept": intercept, 
                "vwin_used": vwin,
                "r_squared": r_value**2 if r_value is not None else None
            }
            
            if slope and abs(slope) > 1e-12:  # Avoid division by very small slopes
                Rsh = abs(1.0 / slope)           # Ω
                out["Rsh_ohm"] = Rsh
                out["Rsh_ohmcm2"] = Rsh * area_cm2
            else:
                print(f"Warning: {direction} shunt calculation - slope too small: {slope}")
            
            return out
        except Exception as e:
            print(f"Error in {direction} shunt calculation: {e}")
            return {}
    
    def estimate_voc(self, df_mode):
        """Estimate Voc by interpolating current to zero"""
        if df_mode is None or df_mode.empty:
            return None
        d = df_mode.copy()
        d["I"] = d["I_mA"] / 1000.0
        d = d.dropna(subset=["Voltage","I"]).sort_values("I")
        try:
            return float(np.interp(0.0, d["I"].values, d["Voltage"].values))
        except Exception:
            return None
    
    def calculate_resistances(self, df):
        """Calculate shunt resistances using ASTM E1036 method for all device-pixel combinations"""
        summary_rows = []
        # Use selected area values if available, otherwise use defaults
        cell_area_light_cm2 = getattr(self, 'selected_light_area', None) or 0.192   # shadow-mask area (LIGHT JV)
        cell_area_dark_cm2 = getattr(self, 'selected_dark_area', None) or 0.6303   # full device area (DARK JV)
        
        print(f"Using areas for ASTM E1036 shunt calculation: Light={cell_area_light_cm2} cm², Dark={cell_area_dark_cm2} cm²")

        for (device, pixel), group in df.groupby(['device', 'pixel']):
            light_data = group[group['mode'] == 'light']
            dark_data = group[group['mode'] == 'dark']
            
            # Initialize variables for results
            light_results = {}
            dark_latest_results = {}
            dark_oldest_results = {}
            
            # Process light data using ASTM E1036 shunt forward/reverse method
            if len(light_data) > 0:
                # Use latest light timestamp if available
                try:
                    light_ts = pd.to_datetime(light_data['timestamp'], errors='coerce')
                    if light_ts.notna().any():
                        light_row = light_data.loc[light_ts.idxmax()]
                    else:
                        light_row = light_data.iloc[0]
                except Exception:
                    light_row = light_data.iloc[0]
                voltage = np.array(light_row['voltage'], dtype=float)
                current = np.array(light_row['current'], dtype=float) * 1000.0  # Convert A to mA
                
                if len(voltage) > 0 and len(current) > 0:
                    try:
                        voc, isc, rsh_fwd, rsh_rev = astm_e1036_shunt_fwd_rev(voltage, current)
                        light_results = {
                            'voc': voc,
                            'isc': isc, 
                            'rsh_fwd': rsh_fwd,
                            'rsh_rev': rsh_rev,
                            'rsh_fwd_ohmcm2': rsh_fwd * cell_area_light_cm2 if rsh_fwd is not None else None,
                            'rsh_rev_ohmcm2': rsh_rev * cell_area_light_cm2 if rsh_rev is not None else None
                        }
                    except Exception as e:
                        print(f"Error calculating light JV shunt resistance for {device}-{pixel}: {e}")
                        light_results = {}
            
            # Process dark data (latest and oldest) using ASTM E1036
            if len(dark_data) > 0:
                ts_series = pd.to_datetime(dark_data.get('timestamp'), errors='coerce')

                # Latest
                try:
                    if ts_series.notna().any():
                        idx_latest = ts_series.idxmax()
                        latest_row = dark_data.loc[idx_latest]
                    else:
                        latest_row = dark_data.iloc[-1]
                    v = np.array(latest_row['voltage'], dtype=float)
                    i = np.array(latest_row['current'], dtype=float) * 1000.0
                    if len(v) > 0 and len(i) > 0:
                        voc, isc, rsh_fwd, rsh_rev = astm_e1036_shunt_fwd_rev(v, i)
                        dark_latest_results = {
                            'voc': voc,
                            'isc': isc,
                            'rsh_fwd': rsh_fwd,
                            'rsh_rev': rsh_rev,
                            'rsh_fwd_ohmcm2': rsh_fwd * cell_area_dark_cm2 if rsh_fwd is not None else None,
                            'rsh_rev_ohmcm2': rsh_rev * cell_area_dark_cm2 if rsh_rev is not None else None
                        }
                except Exception as e:
                    print(f"Error calculating dark JV (latest) shunt for {device}-{pixel}: {e}")
                    dark_latest_results = {}

                # Oldest
                try:
                    if ts_series.notna().any():
                        idx_oldest = ts_series.idxmin()
                        oldest_row = dark_data.loc[idx_oldest]
                    else:
                        oldest_row = dark_data.iloc[0]
                    v = np.array(oldest_row['voltage'], dtype=float)
                    i = np.array(oldest_row['current'], dtype=float) * 1000.0
                    if len(v) > 0 and len(i) > 0:
                        voc, isc, rsh_fwd, rsh_rev = astm_e1036_shunt_fwd_rev(v, i)
                        dark_oldest_results = {
                            'voc': voc,
                            'isc': isc,
                            'rsh_fwd': rsh_fwd,
                            'rsh_rev': rsh_rev,
                            'rsh_fwd_ohmcm2': rsh_fwd * cell_area_dark_cm2 if rsh_fwd is not None else None,
                            'rsh_rev_ohmcm2': rsh_rev * cell_area_dark_cm2 if rsh_rev is not None else None
                        }
                except Exception as e:
                    print(f"Error calculating dark JV (oldest) shunt for {device}-{pixel}: {e}")
                    dark_oldest_results = {}
            
            # Compile summary row with ASTM E1036 forward/reverse shunt resistance
            summary_row = {
                'device': device,
                'pixel': pixel,
                # Light JV ASTM E1036 shunt resistance forward/reverse  
                'light_Voc_V': light_results.get('voc'),
                'light_Isc_mA': light_results.get('isc'),
                'light_Rsh_fwd_ohm': light_results.get('rsh_fwd'),
                'light_Rsh_rev_ohm': light_results.get('rsh_rev'),
                'light_Rsh_fwd_ohmcm2': light_results.get('rsh_fwd_ohmcm2'),
                'light_Rsh_rev_ohmcm2': light_results.get('rsh_rev_ohmcm2'),
                # Dark JV ASTM E1036 shunt resistance forward/reverse
                # For backward-compatibility, keep overall dark_* as LATEST
                'dark_Voc_V': dark_latest_results.get('voc'),
                'dark_Isc_mA': dark_latest_results.get('isc'),
                'dark_Rsh_fwd_ohm': dark_latest_results.get('rsh_fwd'),
                'dark_Rsh_rev_ohm': dark_latest_results.get('rsh_rev'),
                'dark_Rsh_fwd_ohmcm2': dark_latest_results.get('rsh_fwd_ohmcm2'),
                'dark_Rsh_rev_ohmcm2': dark_latest_results.get('rsh_rev_ohmcm2'),
                # New: split by latest/oldest
                'dark_latest_Rsh_fwd_ohmcm2': dark_latest_results.get('rsh_fwd_ohmcm2'),
                'dark_latest_Rsh_rev_ohmcm2': dark_latest_results.get('rsh_rev_ohmcm2'),
                'dark_oldest_Rsh_fwd_ohmcm2': dark_oldest_results.get('rsh_fwd_ohmcm2'),
                'dark_oldest_Rsh_rev_ohmcm2': dark_oldest_results.get('rsh_rev_ohmcm2'),
            }
            
            # Debug: Print calculated resistance values
            print(f"🔍 DEBUG Calculated {device} {pixel}:")
            print(f"   Light: Fwd={light_results.get('rsh_fwd_ohmcm2')}, Rev={light_results.get('rsh_rev_ohmcm2')}")
            print(f"   Dark Latest: Fwd={dark_latest_results.get('rsh_fwd_ohmcm2')}, Rev={dark_latest_results.get('rsh_rev_ohmcm2')}")
            print(f"   Dark Oldest: Fwd={dark_oldest_results.get('rsh_fwd_ohmcm2')}, Rev={dark_oldest_results.get('rsh_rev_ohmcm2')}")
            
            summary_rows.append(summary_row)
        
        return summary_rows
    
    def generate_plots(self, df, summary_rows=None):
        if len(df) == 0:
            return None
            
        pdf_path = "JV_Light_Dark_SideBySide.pdf"
        
        # Plotting constants for visualization
        PIXEL_COLOR = {"a":"tab:blue","b":"tab:red","c":"tab:green","d":"tab:gray"}
        FWD_STYLE, REV_STYLE = "-", "--"
        MIN_J_mAcm2 = 1e-6  # avoid log(0)
        
        def fmt(val):
            """Format resistance values with enhanced handling for edge cases"""
            if val is None:
                return "—"
            if isinstance(val, (int, float)):
                if np.isnan(val) or np.isinf(val):
                    return "—"
                if abs(val) < 1e-6:  # Very small values
                    return "~0"
                if abs(val) > 1e6:   # Very large values
                    return f"{val:.1e}"
                return f"{val:.2f}"
            return "—"
        
        try:
            from matplotlib.ticker import LogLocator, LogFormatterMathtext
            import matplotlib.lines as mlines
            
            # Create resistance lookup dictionary
            resistance_lookup = {}
            if summary_rows:
                for row in summary_rows:
                    key = (row['device'], row['pixel'])
                    resistance_lookup[key] = row
            
            with PdfPages(pdf_path) as pdf:
                devices = sorted(df['device'].unique())  # Sort devices alphabetically
                
                for dev_idx, device in enumerate(devices):
                    if dev_idx % 25 == 0 or dev_idx == len(devices) - 1:
                        self.log_message(f"   Generating page {dev_idx+1}/{len(devices)} for device {device}")
                    
                    device_data = df[df['device'] == device]
                    
                    # Determine oldest vs latest by checking data_age column (set during data prep)
                    # Determine layout based on analysis type and available data
                    analysis_type = self.analysis_type.get()
                    has_multiple_dates = False
                    
                    if 'data_age' in device_data.columns:
                        ages = set(device_data.get('data_age').astype(str).str.lower().unique())
                        has_multiple_dates = 'latest' in ages and 'oldest' in ages
                        self.log_message(f"Device {device}: data_age values found = {ages}, has_multiple_dates = {has_multiple_dates}")
                    else:
                        self.log_message(f"Device {device}: No data_age column found")
                    
                    # Decide on layout based on analysis type
                    use_5_panel = False
                    if analysis_type == "stability":
                        # Stability: Use 5-panel if multiple dates available, otherwise 3-panel
                        use_5_panel = has_multiple_dates
                        layout_reason = "multiple dates available" if has_multiple_dates else "single date available"
                    elif analysis_type == "fabrication":
                        # Fabrication: Always use 3-panel
                        use_5_panel = False
                        layout_reason = "fabrication analysis (always 3 graphs)"
                    else:
                        # Default behavior
                        use_5_panel = has_multiple_dates
                        layout_reason = "default behavior"
                    
                    self.log_message(f"Analysis type: {analysis_type}, Layout: {'5-panel' if use_5_panel else '3-panel'} ({layout_reason})")
                    
                    if use_5_panel:
                        # Create 5-panel layout: Light | Fresh Dark Current | Aged Dark Current | Fresh Dark Log | Aged Dark Log
                        fig, (ax1, ax2, ax3, ax4, ax5) = plt.subplots(1, 5, figsize=(40, 8), sharex=True, sharey=False)
                        fig.suptitle(f"{device} JV Curves: Light vs. Dark (Stability Analysis - Aged & Fresh)", fontsize=16)
                        self.log_message(f"Created 5-panel stability analysis layout for device {device}")
                    else:
                        # Create 3-panel layout: Light | Dark | Dark Log
                        fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(24, 8), sharex=True, sharey=False)
                        analysis_title = "Fabrication Analysis" if analysis_type == "fabrication" else "Stability Analysis"
                        fig.suptitle(f"{device} JV Curves: Light vs. Dark ({analysis_title})", fontsize=16)
                        self.log_message(f"Created 3-panel {analysis_type} analysis layout for device {device}")
                    
                    pixels = device_data['pixel'].unique()
                    ordered = [p for p in ["a","b","c","d"] if p in pixels] + [p for p in pixels if p not in list("abcd")]
                    
                    warned_missing_J = False
                    
                    for pixel in ordered:
                        pixel_data = device_data[device_data['pixel'] == pixel]
                        
                        light_data = pixel_data[pixel_data['mode'] == 'light']
                        dark_data = pixel_data[pixel_data['mode'] == 'dark']
                        
                        # Process LIGHT data (always goes to ax1)
                        if len(light_data) > 0:
                            for _, light_row in light_data.iterrows():
                                try:
                                    base_color = PIXEL_COLOR.get(str(pixel).lower(), "tab:gray")
                                    voltage = np.array(light_row['voltage'], dtype=float)
                                    current_density = np.array(light_row['current_density'], dtype=float) if 'current_density' in light_row else None
                                    
                                    if current_density is not None:
                                        valid_mask = np.isfinite(voltage) & np.isfinite(current_density)
                                        if np.sum(valid_mask) > 0:
                                            sweep_type = light_row.get('sweep', 'Fwd')
                                            sweep_style = REV_STYLE if sweep_type == 'Rev' else FWD_STYLE
                                            sweep_label = "Fwd" if sweep_type == 'Fwd' else "Rev"
                                            line_label = f"{pixel.lower()}-{sweep_label}"
                                            
                                            ax1.plot(voltage[valid_mask], current_density[valid_mask], 
                                                   color=base_color, linestyle=sweep_style, lw=1.8,
                                                   label=line_label)
                                                   
                                            if device == "B25-45-S001-B3":
                                                self.log_message(f"✓ Plotted light data on ax1: {len(voltage[valid_mask])} points")
                                    elif not warned_missing_J:
                                        self.log_message(f"⚠️  {device}: no Current Density column in some LIGHT curves; skipping J plots.")
                                        warned_missing_J = True
                                except Exception as e:
                                    self.log_message(f"Error processing light data for {device} pixel {pixel}: {e}")
                        
                        # Process DARK data
                        if len(dark_data) > 0:
                            analysis_type = self.analysis_type.get()
                            
                            if analysis_type == "fabrication":
                                # For fabrication analysis, use only the most recent dark data
                                # Check if we have selected dates to filter by
                                if hasattr(self, 'selected_dark_dates') and self.selected_dark_dates is not None and len(self.selected_dark_dates) > 0:
                                    # Use the most recent date from selected dates
                                    latest_selected_date = max(self.selected_dark_dates)
                                    self.log_message(f"Fabrication analysis: Filtering to latest selected date: {latest_selected_date}")
                                    
                                    # Filter dark data to only include the latest selected date
                                    if 'data_age' in dark_data.columns:
                                        # Use data_age column if available (preferred method)
                                        aged_dark = dark_data[dark_data['data_age'].astype(str).str.contains(latest_selected_date, na=False)]
                                        if len(aged_dark) == 0:
                                            # Fallback: try matching "latest" if no date match
                                            aged_dark = dark_data[dark_data['data_age'].astype(str).str.lower() == 'latest']
                                    else:
                                        # Fallback: use file path or timestamp filtering
                                        if 'file_path' in dark_data.columns:
                                            aged_dark = dark_data[dark_data['file_path'].astype(str).str.contains(latest_selected_date, na=False)]
                                        else:
                                            # Last resort: use timestamp if available
                                            aged_dark = dark_data
                                    
                                    self.log_message(f"Fabrication analysis: Using {len(aged_dark)} dark measurements from {latest_selected_date} for {device} pixel {pixel}")
                                else:
                                    # No specific dates selected, use most recent data available
                                    if 'timestamp' in dark_data.columns:
                                        ts_series = pd.to_datetime(dark_data['timestamp'], errors='coerce')
                                        if ts_series.notna().any():
                                            latest_ts = ts_series.max()
                                            aged_dark = dark_data[ts_series == latest_ts]
                                            self.log_message(f"Fabrication analysis: Using most recent timestamp data - {len(aged_dark)} dark measurements for {device} pixel {pixel}")
                                        else:
                                            aged_dark = dark_data
                                            self.log_message(f"Fabrication analysis: No timestamp filtering possible - using all {len(aged_dark)} dark measurements for {device} pixel {pixel}")
                                    else:
                                        aged_dark = dark_data
                                        self.log_message(f"Fabrication analysis: Using all available {len(aged_dark)} dark measurements for {device} pixel {pixel}")
                                
                                fresh_dark = pd.DataFrame()
                            else:
                                # Stability analysis: Separate aged and fresh data using data_age (set during data prep)
                                if use_5_panel:
                                    # Use string comparison and handle potential NaN values
                                    aged_dark = dark_data[dark_data['data_age'].astype(str).str.lower() == 'latest']  # "latest" data goes to aged plots
                                    fresh_dark = dark_data[dark_data['data_age'].astype(str).str.lower() == 'oldest']  # "oldest" data goes to fresh plots
                                    
                                    # Fallback: if filtering by data_age fails, use timestamp-based filtering
                                    if len(aged_dark) == 0 or len(fresh_dark) == 0:
                                        ts_series = pd.to_datetime(dark_data['timestamp'], errors='coerce')
                                        if ts_series.notna().any():
                                            latest_ts = ts_series.max()
                                            oldest_ts = ts_series.min()
                                            if len(aged_dark) == 0:
                                                aged_dark = dark_data[ts_series == latest_ts]
                                            if len(fresh_dark) == 0:
                                                fresh_dark = dark_data[ts_series == oldest_ts]
                                else:
                                    aged_dark = dark_data
                                    fresh_dark = pd.DataFrame()
                            
                            # Plot aged dark data 
                            for _, dark_row in aged_dark.iterrows():
                                try:
                                    base_color = PIXEL_COLOR.get(str(pixel).lower(), "tab:gray")
                                    voltage = np.array(dark_row['voltage'], dtype=float)
                                    current_density = np.array(dark_row['current_density'], dtype=float) if 'current_density' in dark_row else None
                                    
                                    if current_density is not None:
                                        valid_mask = np.isfinite(voltage) & np.isfinite(current_density)
                                        if np.sum(valid_mask) > 0:
                                            sweep_type = dark_row.get('sweep', 'Fwd')
                                            sweep_style = REV_STYLE if sweep_type == 'Rev' else FWD_STYLE
                                            sweep_label = "Fwd" if sweep_type == 'Fwd' else "Rev"
                                            line_label = f"{pixel.lower()}-{sweep_label}"
                                            
                                            if use_5_panel:
                                                # Debug: Log current density range for dark data
                                                if device == "B25-53-S001-C3" and pixel == "C3":
                                                    self.log_message(f"🔍 DEBUG Latest Dark {device} {pixel}: V range [{voltage[valid_mask].min():.3f}, {voltage[valid_mask].max():.3f}], J range [{current_density[valid_mask].min():.3f}, {current_density[valid_mask].max():.3f}] mA/cm²")
                                                
                                                # 5-panel layout: Plot aged dark on ax3 and ax5
                                                ax3.plot(voltage[valid_mask], current_density[valid_mask], 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                                
                                                # Aged dark log scale (ax5)
                                                J_plot = np.clip(np.abs(current_density[valid_mask]), MIN_J_mAcm2, None)
                                                ax5.plot(voltage[valid_mask], J_plot, 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                            else:
                                                # 3-panel layout: Plot dark data on ax2 and ax3
                                                ax2.plot(voltage[valid_mask], current_density[valid_mask], 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                                
                                                # Dark log scale (ax3)
                                                J_plot = np.clip(np.abs(current_density[valid_mask]), MIN_J_mAcm2, None)
                                                ax3.plot(voltage[valid_mask], J_plot, 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                        else:
                                            if device == "B25-45-S001-B3":
                                                self.log_message(f"No valid data points for aged dark data (voltage/current issues)")
                                    elif not warned_missing_J:
                                        self.log_message(f"⚠️  {device}: no Current Density column in some DARK curves; skipping J plots.")
                                        warned_missing_J = True
                                except Exception as e:
                                    self.log_message(f"Error processing latest dark data for {device} pixel {pixel}: {e}")
                            
                            # Plot fresh dark data (only if we have 5-panel layout) - was "oldest"
                            if use_5_panel and len(fresh_dark) > 0:
                                for _, dark_row in fresh_dark.iterrows():
                                    try:
                                        base_color = PIXEL_COLOR.get(str(pixel).lower(), "tab:gray")
                                        voltage = np.array(dark_row['voltage'], dtype=float)
                                        current_density = np.array(dark_row['current_density'], dtype=float) if 'current_density' in dark_row else None
                                        
                                        if current_density is not None:
                                            valid_mask = np.isfinite(voltage) & np.isfinite(current_density)
                                            if np.sum(valid_mask) > 0:
                                                sweep_type = dark_row.get('sweep', 'Fwd')
                                                sweep_style = REV_STYLE if sweep_type == 'Rev' else FWD_STYLE
                                                sweep_label = "Fwd" if sweep_type == 'Fwd' else "Rev"
                                                line_label = f"{pixel.lower()}-{sweep_label}"
                                                
                                                # Fresh dark current density (ax2) - was "oldest"
                                                ax2.plot(voltage[valid_mask], current_density[valid_mask], 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                                
                                                # Fresh dark log scale (ax4) - was "oldest" 
                                                J_plot = np.clip(np.abs(current_density[valid_mask]), MIN_J_mAcm2, None)
                                                ax4.plot(voltage[valid_mask], J_plot, 
                                                       color=base_color, linestyle=sweep_style, lw=1.8,
                                                       label=line_label)
                                            else:
                                                if device == "B25-45-S001-B3":
                                                    self.log_message(f"No valid data points for oldest dark data (voltage/current issues)")
                                        elif not warned_missing_J:
                                            self.log_message(f"⚠️  {device}: no Current Density column in some DARK curves; skipping J plots.")
                                            warned_missing_J = True
                                    except Exception as e:
                                        self.log_message(f"Error processing oldest dark data for {device} pixel {pixel}: {e}")
                            else:
                                if device == "B25-45-S001-B3":
                                    self.log_message(f"Skipping fresh dark data plot - use_5_panel={use_5_panel}, fresh_dark count={len(fresh_dark)}")
                    
                    # Format axes for optimal display
                    analysis_type = self.analysis_type.get()
                    
                    if use_5_panel:
                        # 5-panel layout: Light | Fresh Dark | Aged Dark | Fresh Dark Log | Aged Dark Log  
                        axes_config = [
                            (ax1, "Light JV (Current Density)"),
                            (ax2, "Dark JV (Current Density) - Fresh"),
                            (ax3, "Dark JV (Current Density) - Aged"),
                            (ax4, "Dark JV |J| (log scale) - Fresh"),
                            (ax5, "Dark JV |J| (log scale) - Aged")
                        ]
                        
                        # Format linear current density axes (ax1, ax2, ax3)
                        for ax, title in [(ax1, axes_config[0][1]), (ax2, axes_config[1][1]), (ax3, axes_config[2][1])]:
                            ax.axhline(0, color="k", lw=0.7, alpha=0.4)
                            ax.axvline(0, color="k", lw=0.7, alpha=0.4)
                            ax.set_title(title)
                            ax.set_xlabel("Voltage (V)")
                            ax.set_ylabel("Current Density (mA/cm²)")
                            ax.grid(True, linestyle="--", alpha=0.55)
                        
                        # Format log scale axes (ax4, ax5)
                        for ax, title in [(ax4, axes_config[3][1]), (ax5, axes_config[4][1])]:
                            ax.set_title(title)
                            ax.set_xlabel("Voltage (V)")
                            ax.set_ylabel("[Current Density] (mA/cm²)")
                            ax.set_yscale("log", base=10)
                            ax.yaxis.set_major_locator(LogLocator(base=10.0))
                            ax.yaxis.set_minor_locator(LogLocator(base=10.0, subs=np.arange(2, 10) * 0.1))
                            ax.yaxis.set_major_formatter(LogFormatterMathtext(base=10.0))
                            ax.grid(True, which="both", linestyle="--", alpha=0.55)
                    else:
                        # 3-panel layout  
                        if analysis_type == "fabrication":
                            # Fabrication analysis: Light JV, Dark JV (Linear), Dark JV (Log)
                            panel_titles = [
                                "Light JV (Current Density)",
                                "Dark JV (Current Density) - Selected Date",
                                "Dark JV |J| (log scale) - Selected Date"
                            ]
                        else:
                            # Stability analysis fallback to 3-panel
                            panel_titles = [
                                "Light JV (Current Density)",
                                "Dark JV (Current Density)",
                                "Dark JV |J| (log scale)"
                            ]
                        
                        for ax, title in [(ax1, panel_titles[0]), (ax2, panel_titles[1])]:
                            ax.axhline(0, color="k", lw=0.7, alpha=0.4)
                            ax.axvline(0, color="k", lw=0.7, alpha=0.4)
                            ax.set_title(title)
                            ax.set_xlabel("Voltage (V)")
                            ax.set_ylabel("Current Density (mA/cm²)")
                            ax.grid(True, linestyle="--", alpha=0.55)
                        
                        ax3.set_title(panel_titles[2])
                        ax3.set_xlabel("Voltage (V)")
                        ax3.set_ylabel("[Current Density] (mA/cm²)")
                        ax3.set_yscale("log", base=10)
                        ax3.yaxis.set_major_locator(LogLocator(base=10.0))
                        ax3.yaxis.set_minor_locator(LogLocator(base=10.0, subs=np.arange(2, 10) * 0.1))
                        ax3.yaxis.set_major_formatter(LogFormatterMathtext(base=10.0))
                        ax3.grid(True, which="both", linestyle="--", alpha=0.55)
                    
                    # Add legends - simplified for clarity
                    pixel_handles = [mlines.Line2D([], [], color=PIXEL_COLOR.get(str(p).lower(), "tab:gray"),
                                                   linestyle='-', label=str(p).lower()) for p in ordered]
                    
                    # Sweep style handles
                    style_handles = [
                        mlines.Line2D([], [], color="black", linestyle=FWD_STYLE, label="forward"),
                        mlines.Line2D([], [], color="black", linestyle=REV_STYLE, label="reverse"),
                    ]
                    
                    handles = pixel_handles + style_handles
                    
                    if use_5_panel:
                        # 5-panel layout legends
                        for ax in (ax1, ax2, ax3, ax4, ax5):
                            ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.18),
                                      ncol=max(6, len(handles)), frameon=True)
                    else:
                        # 3-panel layout legends
                        for ax in (ax1, ax2, ax3):
                            ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.18),
                                      ncol=max(6, len(handles)), frameon=True)
                    
                    # Add ASTM E1036 forward/reverse shunt resistance results boxes
                    y_anch = 0.15
                    light_lines = ["Shunt (Ω·cm²)"]
                    dark_fresh_lines = ["Shunt (Ω·cm²) - Fresh"]
                    dark_aged_lines = ["Shunt (Ω·cm²) - Aged"]
                    
                    # Debug: Check what resistance data is available
                    print(f"🔍 DEBUG Text Box {device}: resistance_lookup has {len(resistance_lookup)} entries")
                    for key in resistance_lookup.keys():
                        print(f"   Key available: {key}")
                    
                    for p in ordered:
                        # Get actual ASTM E1036 shunt values from calculation
                        res_key = (device, p)
                        resistance_data = resistance_lookup.get(res_key, {})
                        
                        # Debug: Check what's available for this specific pixel
                        print(f"🔍 DEBUG {device} {p}: resistance_data keys = {list(resistance_data.keys())}")
                        
                        # Light and Dark JV forward/reverse shunt resistance
                        light_rsh_fwd = resistance_data.get('light_Rsh_fwd_ohmcm2', None)
                        light_rsh_rev = resistance_data.get('light_Rsh_rev_ohmcm2', None)
                        # Use split aged/fresh dark values (swapped from latest/oldest)
                        dark_aged_rsh_fwd = resistance_data.get('dark_latest_Rsh_fwd_ohmcm2', resistance_data.get('dark_Rsh_fwd_ohmcm2', None))
                        dark_aged_rsh_rev = resistance_data.get('dark_latest_Rsh_rev_ohmcm2', resistance_data.get('dark_Rsh_rev_ohmcm2', None))
                        dark_fresh_rsh_fwd = resistance_data.get('dark_oldest_Rsh_fwd_ohmcm2', None)
                        dark_fresh_rsh_rev = resistance_data.get('dark_oldest_Rsh_rev_ohmcm2', None)
                        
                        # Debug: Check actual values being used
                        print(f"   Light: Fwd={light_rsh_fwd}, Rev={light_rsh_rev}")
                        print(f"   Dark Fresh: Fwd={dark_fresh_rsh_fwd}, Rev={dark_fresh_rsh_rev}")
                        print(f"   Dark Aged:  Fwd={dark_aged_rsh_fwd}, Rev={dark_aged_rsh_rev}")
                        
                        light_lines.append(f"px {str(p).lower()}: Fwd {fmt(light_rsh_fwd)} | Rev {fmt(light_rsh_rev)}")
                        dark_fresh_lines.append(f"px {str(p).lower()}: Fwd {fmt(dark_fresh_rsh_fwd)} | Rev {fmt(dark_fresh_rsh_rev)}")
                        dark_aged_lines.append(f"px {str(p).lower()}: Fwd {fmt(dark_aged_rsh_fwd)} | Rev {fmt(dark_aged_rsh_rev)}")
                    
                    # Debug: Check final text content
                    print(f"🔍 DEBUG Final light_lines: {light_lines}")
                    print(f"🔍 DEBUG Final dark_fresh_lines: {dark_fresh_lines}")
                    print(f"🔍 DEBUG Final dark_aged_lines: {dark_aged_lines}")
                    
                    box_style = dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.85)
                    
                    # Add text boxes based on layout type
                    if use_5_panel:
                        # 5-panel layout: Light | Fresh Dark | Aged Dark | Fresh Dark Log | Aged Dark Log
                        ax1.text(0.50, y_anch, "\n".join(light_lines), transform=ax1.transAxes,
                                 va="bottom", ha="center", fontsize=10, bbox=box_style)
                        ax2.text(0.50, y_anch, "\n".join(dark_fresh_lines), transform=ax2.transAxes,
                                 va="bottom", ha="center", fontsize=10, bbox=box_style)
                        ax3.text(0.50, y_anch, "\n".join(dark_aged_lines), transform=ax3.transAxes,
                                 va="bottom", ha="center", fontsize=10, bbox=box_style)
                    else:
                        # 3-panel layout: Light | Dark | Dark Log  
                        # Use simple dark resistance values (not split into fresh/aged)
                        dark_lines = ["Shunt (Ω·cm²)"]
                        for p in ordered:
                            res_key = (device, p)
                            resistance_data = resistance_lookup.get(res_key, {})
                            dark_rsh_fwd = resistance_data.get('dark_Rsh_fwd_ohmcm2', None)
                            dark_rsh_rev = resistance_data.get('dark_Rsh_rev_ohmcm2', None)
                            dark_lines.append(f"px {str(p).lower()}: Fwd {fmt(dark_rsh_fwd)} | Rev {fmt(dark_rsh_rev)}")
                        
                        ax1.text(0.50, y_anch, "\n".join(light_lines), transform=ax1.transAxes,
                                 va="bottom", ha="center", fontsize=10, bbox=box_style)
                        ax2.text(0.50, y_anch, "\n".join(dark_lines), transform=ax2.transAxes,
                                 va="bottom", ha="center", fontsize=10, bbox=box_style)
                    
                    # Set axis limits for optimal viewing
                    if not device_data.empty:
                        # Get voltage range from all data
                        all_voltages = []
                        for _, row in device_data.iterrows():
                            try:
                                voltage = np.array(row['voltage'], dtype=float)
                                valid_voltage = voltage[np.isfinite(voltage)]
                                if len(valid_voltage) > 0:
                                    all_voltages.extend(valid_voltage)
                            except:
                                pass
                        
                        if all_voltages:
                            xmin, xmax = min(all_voltages), max(all_voltages)
                            xpad = 0.05 * (xmax - xmin if xmax > xmin else 1)
                            
                            if use_5_panel:
                                # 5-panel layout
                                for ax in (ax1, ax2, ax3, ax4, ax5):
                                    ax.set_xlim(xmin - xpad, xmax + xpad)
                            else:
                                # 3-panel layout
                                for ax in (ax1, ax2, ax3):
                                    ax.set_xlim(xmin - xpad, xmax + xpad)
                        
                        # Set Y limits for current density
                        def set_y_from_J(ax, mode_data):
                            all_j = []
                            for _, row in mode_data.iterrows():
                                try:
                                    if 'current_density' in row:
                                        j = np.array(row['current_density'], dtype=float)
                                        valid_j = j[np.isfinite(j)]
                                        if len(valid_j) > 0:
                                            all_j.extend(valid_j)
                                except:
                                    pass
                            if all_j:
                                ymin, ymax = min(all_j), max(all_j)
                                span = ymax - ymin or max(abs(ymax), 1e-6)
                                ypad = 0.08 * span
                                ax.set_ylim(ymin - ypad, ymax + ypad)
                        
                        # Set Y limits for light data
                        set_y_from_J(ax1, device_data[device_data['mode'] == 'light'])
                        
                        # Collect actual plotted dark data for adaptive scaling
                        actual_aged_dark = pd.DataFrame()
                        actual_fresh_dark = pd.DataFrame()
                        
                        # Reconstruct the actual plotted data by going through the same logic as plotting
                        all_dark_data_for_device = device_data[device_data['mode'] == 'dark']
                        analysis_type = self.analysis_type.get()
                        
                        for pixel in ordered:
                            pixel_dark_data = all_dark_data_for_device[all_dark_data_for_device['pixel'] == pixel]
                            
                            if len(pixel_dark_data) > 0:
                                if analysis_type == "fabrication":
                                    # For fabrication analysis, use only the most recent dark data
                                    if hasattr(self, 'selected_dark_dates') and self.selected_dark_dates is not None and len(self.selected_dark_dates) > 0:
                                        latest_selected_date = max(self.selected_dark_dates)
                                        if 'data_age' in pixel_dark_data.columns:
                                            filtered_dark = pixel_dark_data[pixel_dark_data['data_age'].astype(str).str.contains(latest_selected_date, na=False)]
                                            if len(filtered_dark) == 0:
                                                filtered_dark = pixel_dark_data[pixel_dark_data['data_age'].astype(str).str.lower() == 'latest']
                                        else:
                                            if 'file_path' in pixel_dark_data.columns:
                                                filtered_dark = pixel_dark_data[pixel_dark_data['file_path'].astype(str).str.contains(latest_selected_date, na=False)]
                                            else:
                                                filtered_dark = pixel_dark_data
                                        actual_aged_dark = pd.concat([actual_aged_dark, filtered_dark], ignore_index=True)
                                    else:
                                        if 'timestamp' in pixel_dark_data.columns:
                                            ts_series = pd.to_datetime(pixel_dark_data['timestamp'], errors='coerce')
                                            if ts_series.notna().any():
                                                latest_ts = ts_series.max()
                                                filtered_dark = pixel_dark_data[ts_series == latest_ts]
                                                actual_aged_dark = pd.concat([actual_aged_dark, filtered_dark], ignore_index=True)
                                            else:
                                                actual_aged_dark = pd.concat([actual_aged_dark, pixel_dark_data], ignore_index=True)
                                        else:
                                            actual_aged_dark = pd.concat([actual_aged_dark, pixel_dark_data], ignore_index=True)
                                else:
                                    # Stability analysis: Separate aged and fresh data
                                    if use_5_panel:
                                        pixel_aged_dark = pixel_dark_data[pixel_dark_data['data_age'].astype(str).str.lower() == 'latest']
                                        pixel_fresh_dark = pixel_dark_data[pixel_dark_data['data_age'].astype(str).str.lower() == 'oldest']
                                        actual_aged_dark = pd.concat([actual_aged_dark, pixel_aged_dark], ignore_index=True)
                                        actual_fresh_dark = pd.concat([actual_fresh_dark, pixel_fresh_dark], ignore_index=True)
                                    else:
                                        # 3-panel: all dark data goes to aged
                                        actual_aged_dark = pd.concat([actual_aged_dark, pixel_dark_data], ignore_index=True)
                        
                        # Set Y limits for dark data using actual plotted data
                        if use_5_panel:
                            # 5-panel layout: aged data on ax3, fresh data on ax2
                            if len(actual_aged_dark) > 0:
                                set_y_from_J(ax3, actual_aged_dark)  # Aged on ax3 - uses actual plotted data
                            if len(actual_fresh_dark) > 0:
                                set_y_from_J(ax2, actual_fresh_dark)  # Fresh on ax2 - uses actual plotted data
                        else:
                            # 3-panel layout: all dark data on ax2
                            if len(actual_aged_dark) > 0:
                                set_y_from_J(ax2, actual_aged_dark)  # Uses actual plotted data
                        
                        # Log y limits for dark data
                        def set_log_y_from_dark_J(ax, dark_data):
                            all_j_dark = []
                            for _, row in dark_data.iterrows():
                                try:
                                    if 'current_density' in row:
                                        j = np.array(row['current_density'], dtype=float)
                                        valid_j = j[np.isfinite(j)]
                                        if len(valid_j) > 0:
                                            all_j_dark.extend(np.abs(valid_j))
                                except:
                                    pass
                            
                            if all_j_dark:
                                J = np.clip(all_j_dark, MIN_J_mAcm2, None)
                                lower = 10**np.floor(np.log10(min(J)))
                                upper = 10**np.ceil(np.log10(max(J)))
                                ax.set_ylim(lower, upper)
                        
                        # Set log Y limits for dark data using actual plotted data
                        if use_5_panel:
                            # 5-panel layout: aged data on ax5, fresh data on ax4
                            if len(actual_aged_dark) > 0:
                                set_log_y_from_dark_J(ax5, actual_aged_dark)  # Aged on ax5 - uses actual plotted data
                            if len(actual_fresh_dark) > 0:
                                set_log_y_from_dark_J(ax4, actual_fresh_dark)  # Fresh on ax4 - uses actual plotted data
                        else:
                            # 3-panel layout: all dark data on ax3
                            if len(actual_aged_dark) > 0:
                                set_log_y_from_dark_J(ax3, actual_aged_dark)  # Uses actual plotted data
                    
                    fig.tight_layout(rect=[0, 0.20, 1, 0.95])
                    pdf.savefig(fig)
                    plt.close(fig)
            
            return pdf_path
            
        except Exception as e:
            self.log_message(f"Error generating plots: {e}")
            import traceback
            self.log_message(f"Full traceback: {traceback.format_exc()}")
            return None
    
    def generate_correlation_plots(self, summary_rows):
        """
        Generate correlation plots showing Light vs Dark shunt resistance for each device.
        Creates one page per device with 4 lines: aged fwd/rev (blue solid/dotted) and fresh fwd/rev (red solid/dotted).
        """
        if not summary_rows:
            self.log_message("No resistance data available for correlation plots")
            return None
            
        pdf_path = "JV_Light_Dark_Correlation.pdf"
        
        try:
            import matplotlib.pyplot as plt
            from matplotlib.backends.backend_pdf import PdfPages
            import matplotlib.lines as mlines
            import numpy as np
            from scipy.stats import linregress
            
            # Convert summary rows to DataFrame for easier processing
            import pandas as pd
            df_summary = pd.DataFrame(summary_rows)
            
            # Extract batch numbers from device names
            def extract_batch_number(device_name):
                import re
                # Handle various batch patterns: B25-44, #B25-44, etc.
                batch_pattern = re.compile(r"#?B\d{2}-(\d{2})-", re.IGNORECASE)
                match = batch_pattern.search(str(device_name))
                return int(match.group(1)) if match else None
            
            df_summary['batch'] = df_summary['device'].apply(extract_batch_number)
            df_summary = df_summary.dropna(subset=['batch'])  # Remove devices without batch info
            
            if df_summary.empty:
                self.log_message("No valid batch data found for correlation plots")
                return None
            
            # Filter out invalid resistance values (None, NaN, negative, or zero)
            def is_valid_resistance(value):
                return (value is not None and 
                       not (isinstance(value, float) and (np.isnan(value) or np.isinf(value))) and
                       value > 0)
            
            with PdfPages(pdf_path) as pdf:
                # Group by device and create one plot per device
                devices = sorted(df_summary['device'].unique())
                
                for dev_idx, device in enumerate(devices):
                    device_data = df_summary[df_summary['device'] == device]
                    batch_num = device_data['batch'].iloc[0]
                    
                    # Skip devices with insufficient data
                    if len(device_data) < 1:
                        continue
                    
                    if dev_idx % 10 == 0 or dev_idx == len(devices) - 1:
                        self.log_message(f"Generating correlation plot {dev_idx+1}/{len(devices)} for device {device}")
                    
                    # Create figure for this device
                    fig, ax = plt.subplots(1, 1, figsize=(12, 10))
                    fig.suptitle(f"Light/Dark Shunt Correlation - {device} (Batch {batch_num})", 
                               fontsize=16, fontweight='bold')
                    
                    # Collect data points for 4 different line types
                    # Each pixel contributes up to 4 points: Light vs (Fresh Fwd/Rev, Aged Fwd/Rev)
                    fresh_fwd_pairs = []  # (light_value, dark_fresh_fwd)
                    fresh_rev_pairs = []  # (light_value, dark_fresh_rev)
                    aged_fwd_pairs = []   # (light_value, dark_aged_fwd)
                    aged_rev_pairs = []   # (light_value, dark_aged_rev)
                    
                    # Process each pixel in the device
                    for _, row in device_data.iterrows():
                        pixel = row['pixel']
                        
                        # Get light resistance values (same for all comparisons)
                        light_fwd = row.get('light_Rsh_fwd_ohmcm2')
                        light_rev = row.get('light_Rsh_rev_ohmcm2')
                        
                        # Get dark resistance values for different conditions
                        # Fresh (oldest) dark values
                        dark_fresh_fwd = row.get('dark_oldest_Rsh_fwd_ohmcm2')
                        dark_fresh_rev = row.get('dark_oldest_Rsh_rev_ohmcm2')
                        
                        # Aged (latest) dark values
                        dark_aged_fwd = row.get('dark_latest_Rsh_fwd_ohmcm2', row.get('dark_Rsh_fwd_ohmcm2'))
                        dark_aged_rev = row.get('dark_latest_Rsh_rev_ohmcm2', row.get('dark_Rsh_rev_ohmcm2'))
                        
                        # Create correlation pairs: Light vs Dark for each condition
                        # Fresh Forward: Light Fwd vs Dark Fresh Fwd
                        if is_valid_resistance(light_fwd) and is_valid_resistance(dark_fresh_fwd):
                            fresh_fwd_pairs.append((dark_fresh_fwd, light_fwd, f'{pixel}'))
                        
                        # Fresh Reverse: Light Rev vs Dark Fresh Rev
                        if is_valid_resistance(light_rev) and is_valid_resistance(dark_fresh_rev):
                            fresh_rev_pairs.append((dark_fresh_rev, light_rev, f'{pixel}'))
                        
                        # Aged Forward: Light Fwd vs Dark Aged Fwd
                        if is_valid_resistance(light_fwd) and is_valid_resistance(dark_aged_fwd):
                            aged_fwd_pairs.append((dark_aged_fwd, light_fwd, f'{pixel}'))
                        
                        # Aged Reverse: Light Rev vs Dark Aged Rev
                        if is_valid_resistance(light_rev) and is_valid_resistance(dark_aged_rev):
                            aged_rev_pairs.append((dark_aged_rev, light_rev, f'{pixel}'))
                    
                    # Plot the 4 different line types with connecting lines
                    legend_handles = []
                    
                    # Fresh Forward (Solid Red): Light vs Dark Fresh Forward
                    if fresh_fwd_pairs:
                        # Sort by dark value (x-axis) for proper line connection
                        fresh_fwd_pairs.sort(key=lambda x: x[0])
                        x_vals = [pair[0] for pair in fresh_fwd_pairs]  # dark values
                        y_vals = [pair[1] for pair in fresh_fwd_pairs]  # light values
                        
                        ax.plot(x_vals, y_vals, color='tab:red', linestyle='-', linewidth=2, 
                               marker='o', markersize=8, markeredgecolor='black', markeredgewidth=0.5,
                               alpha=0.8, label='Fresh Forward')
                        legend_handles.append(mlines.Line2D([], [], color='tab:red', marker='o', 
                                                          linestyle='-', linewidth=2, markersize=8, 
                                                          label='Fresh Forward'))
                    
                    # Fresh Reverse (Dotted Red): Light vs Dark Fresh Reverse
                    if fresh_rev_pairs:
                        # Sort by dark value (x-axis) for proper line connection
                        fresh_rev_pairs.sort(key=lambda x: x[0])
                        x_vals = [pair[0] for pair in fresh_rev_pairs]  # dark values
                        y_vals = [pair[1] for pair in fresh_rev_pairs]  # light values
                        
                        ax.plot(x_vals, y_vals, color='tab:red', linestyle=':', linewidth=2, 
                               marker='^', markersize=8, markeredgecolor='black', markeredgewidth=0.5,
                               alpha=0.8, label='Fresh Reverse')
                        legend_handles.append(mlines.Line2D([], [], color='tab:red', marker='^', 
                                                          linestyle=':', linewidth=2, markersize=8, 
                                                          label='Fresh Reverse'))
                    
                    # Aged Forward (Solid Blue): Light vs Dark Aged Forward
                    if aged_fwd_pairs:
                        # Sort by dark value (x-axis) for proper line connection
                        aged_fwd_pairs.sort(key=lambda x: x[0])
                        x_vals = [pair[0] for pair in aged_fwd_pairs]  # dark values
                        y_vals = [pair[1] for pair in aged_fwd_pairs]  # light values
                        
                        ax.plot(x_vals, y_vals, color='tab:blue', linestyle='-', linewidth=2, 
                               marker='s', markersize=8, markeredgecolor='black', markeredgewidth=0.5,
                               alpha=0.8, label='Aged Forward')
                        legend_handles.append(mlines.Line2D([], [], color='tab:blue', marker='s', 
                                                          linestyle='-', linewidth=2, markersize=8, 
                                                          label='Aged Forward'))
                    
                    # Aged Reverse (Dotted Blue): Light vs Dark Aged Reverse
                    if aged_rev_pairs:
                        # Sort by dark value (x-axis) for proper line connection
                        aged_rev_pairs.sort(key=lambda x: x[0])
                        x_vals = [pair[0] for pair in aged_rev_pairs]  # dark values
                        y_vals = [pair[1] for pair in aged_rev_pairs]  # light values
                        
                        ax.plot(x_vals, y_vals, color='tab:blue', linestyle=':', linewidth=2, 
                               marker='D', markersize=8, markeredgecolor='black', markeredgewidth=0.5,
                               alpha=0.8, label='Aged Reverse')
                        legend_handles.append(mlines.Line2D([], [], color='tab:blue', marker='D', 
                                                          linestyle=':', linewidth=2, markersize=8, 
                                                          label='Aged Reverse'))
                    
                    # Collect all data points for axis limits and correlation calculation
                    all_dark_values = []
                    all_light_values = []
                    
                    # Extract values from all pairs
                    for pair in fresh_fwd_pairs + fresh_rev_pairs + aged_fwd_pairs + aged_rev_pairs:
                        all_dark_values.append(pair[0])  # dark value (x-axis)
                        all_light_values.append(pair[1])  # light value (y-axis)
                    
                    # Calculate overall correlation for statistics (but don't plot trend line)
                    correlation_r2 = None
                    if len(all_dark_values) >= 2:
                        try:
                            slope, intercept, r_value, p_value, std_err = linregress(all_dark_values, all_light_values)
                            correlation_r2 = r_value**2
                        except Exception:
                            pass
                    
                    # Format axes
                    ax.set_xlabel("Dark Shunt (ohm·cm²)", fontsize=14)
                    ax.set_ylabel("Light pseudo-shunt (ohm·cm²)", fontsize=14)
                    ax.grid(True, alpha=0.3)
                    ax.tick_params(axis='both', which='major', labelsize=12)
                    
                    # Set reasonable axis limits
                    if all_dark_values and all_light_values:
                        x_margin = 0.1 * (max(all_dark_values) - min(all_dark_values)) if len(set(all_dark_values)) > 1 else 100
                        y_margin = 0.1 * (max(all_light_values) - min(all_light_values)) if len(set(all_light_values)) > 1 else 100
                        ax.set_xlim(max(0, min(all_dark_values) - x_margin), 
                                   max(all_dark_values) + x_margin)
                        ax.set_ylim(max(0, min(all_light_values) - y_margin), 
                                   max(all_light_values) + y_margin)
                    
                    # Add legend with improved positioning
                    if legend_handles:
                        ax.legend(handles=legend_handles, loc='lower right', frameon=True, 
                                 fancybox=True, shadow=True, fontsize=11, 
                                 bbox_to_anchor=(0.98, 0.02))
                    
                    # Add device statistics text box (simplified to match reference)
                    stats_text = f"{device}"
                    if correlation_r2 is not None:
                        stats_text += f"\nR² = {correlation_r2:.3f}"
                    
                    ax.text(0.02, 0.98, stats_text, transform=ax.transAxes, 
                           verticalalignment='top', fontsize=12, fontweight='bold',
                           bbox=dict(boxstyle="round,pad=0.3", 
                           facecolor="white", alpha=0.9, edgecolor="gray"))
                    
                    plt.tight_layout()
                    pdf.savefig(fig, dpi=300, bbox_inches='tight')
                    plt.close(fig)
                
                self.log_message(f"Correlation plots saved to: {pdf_path}")
            
            return pdf_path
            
        except Exception as e:
            self.log_message(f"Error generating correlation plots: {e}")
            import traceback
            self.log_message(f"Full traceback: {traceback.format_exc()}")
            return None
    
    def open_csv(self):
        """Open the CSV file"""
        file_path = self.csv_path.get()
        if file_path and Path(file_path).exists():
            os.startfile(file_path)
    
    def open_pdf(self):
        """Open the JV Analysis PDF file"""
        file_path = self.pdf_path.get()
        if file_path and Path(file_path).exists():
            os.startfile(file_path)
    
    def open_correlation_pdf(self):
        """Open the Correlation Analysis PDF file"""
        file_path = self.correlation_pdf_path.get()
        if file_path and Path(file_path).exists():
            os.startfile(file_path)
    
    def open_output_folder(self):
        """Open the output folder"""
        folder_path = self.output_folder.get()
        if folder_path and Path(folder_path).exists():
            os.startfile(folder_path)
    
    def run(self):
        """Run the GUI"""
        self.window.mainloop()

if __name__ == '__main__':
    app = DarkJVAnalyzer()
    app.run()