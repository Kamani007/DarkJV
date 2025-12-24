# Documentation for 2-station.py - Dual Station Dark JV Analysis Tool

## Overview
`2-station.py` is an enhanced version of the Dark JV Analysis Tool that supports **dual-station measurement setups**. It extends the functionality of `1.py` to handle data from multiple measurement stations (LS and Sunbrick), enabling comparative analysis and data from different testing locations.

## Purpose
This tool is specifically designed for:
- **Multi-Station Analysis**: Processing data from both LS and Sunbrick measurement stations
- **Station Comparison**: Comparing measurements from different stations for the same devices
- **Unified Data Management**: Consolidating data from a centralized downloads folder structure
- **Stability and Fabrication Analysis**: Supporting both analysis modes across multiple stations

---

## Key Differences from 1.py

### 1. **Station Selection Feature** ⭐ NEW
The most significant enhancement is the station selection system:

```python
# Station selection (ls or sunbrick) for dual-station setup
self.selected_station = tk.StringVar(value="ls")  # Default to LS station
```

**User Interface Addition**:
- Station Selection Frame with radio buttons
- Options: "LS Station" or "Sunbrick Station"
- Positioned at the top of the Data Selection tab
- Affects which data folders are loaded

### 2. **Modified Data Path Structure** ⭐ NEW
Different base path configuration:

**1.py Path Structure**:
```python
synology_base = user_home / "SynologyDrive" / "Rayleigh" / "Lab Data" / "Sunbrick station" / "device data"
self.light_base_path = synology_base / "1-Re-Measurements"
self.dark_base_path = synology_base / "6-Dark Jsc"
```

**2-station.py Path Structure**:
```python
downloads_base = user_home / "Downloads" / "devices"
self.light_base_path = downloads_base  # Both light and dark from same base
self.dark_base_path = downloads_base
```

**Key Difference**: 
- Uses centralized `Downloads/devices` folder structure
- Both light and dark data in same location
- Supports multiple stations within this structure

### 3. **Station-Specific Data Loading** ⭐ NEW
The folder scanning and batch detection functions are adapted to:
- Filter data by selected station
- Look for station identifiers in folder names or metadata
- Maintain separation of station-specific measurements

### 4. **Enhanced GUI Layout**
Additional UI component in `create_data_selection_tab`:

```python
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
              # ... styling continues
```

---

## Application Architecture

### Main Class: `DarkJVAnalyzer`
Inherits and extends the architecture from `1.py` with station-specific enhancements.

#### Key Additional Instance Variables

```python
self.selected_station = "ls"  # Current station: "ls" or "sunbrick"
```

#### Modified Initialization

The `__init__` method includes:
1. All features from `1.py`
2. Station selection variable initialization
3. Modified path configuration for dual-station support
4. Station-aware batch scanning

---

## Dual-Station Data Management

### Station-Specific Folder Structure

Expected directory organization:
```
Downloads/
└── devices/
    ├── ls/                          # LS Station data
    │   ├── light/                   # Light JV measurements
    │   │   └── B25-45-S001-D3/
    │   │       └── 2025-09-16/
    │   │           └── ...a data.csv
    │   └── dark/                    # Dark JV measurements
    │       └── B25-45-S001-D3/
    │           └── 2025-09-16/
    │               └── ...a data.csv
    └── sunbrick/                    # Sunbrick Station data
        ├── light/
        │   └── B25-53-S002-B3/
        │       └── 2025-10-01/
        │           └── ...a data.csv
        └── dark/
            └── B25-53-S002-B3/
                └── 2025-10-01/
                    └── ...a data.csv
```

### Station Selection Workflow

1. **User Selects Station**
   - Clicks radio button (LS or Sunbrick)
   - `self.selected_station` variable updated
   - Triggers batch refresh

2. **Batch Scanning Adjusts**
   - Scans only folders in selected station's directory
   - Updates batch dropdown with station-specific batches

3. **Date Selection Filters**
   - Shows dates available for selected station only
   - Displays station-specific cell areas

4. **Analysis Processing**
   - Loads data from station-specific folders
   - Tags results with station identifier
   - Enables cross-station comparison if needed

---

## Modified Core Functions

### Station-Aware Batch Scanning

```python
def scan_batch_numbers(self, base_path):
    """
    Scan for batch numbers in station-specific paths
    Enhanced to filter by selected_station
    """
    station = self.selected_station.get()  # "ls" or "sunbrick"
    station_path = base_path / station
    
    # Scan only within selected station's folder
    # ... batch detection logic
```

### Station-Specific Device Discovery

```python
def find_devices_for_batch_and_date(self, base_path, batch_num, selected_dates=None):
    """
    Find devices in station-specific folders
    """
    station = self.selected_station.get()
    light_path = base_path / station / "light"
    dark_path = base_path / station / "dark"
    
    # Search for devices in station-specific paths
    # ... device discovery logic
```

### Enhanced Data Loading

```python
def load_measurements(self, base_path, mode):
    """
    Load measurements with station context
    Adds station identifier to measurement metadata
    """
    station = self.selected_station.get()
    station_path = base_path / station / mode  # mode = "light" or "dark"
    
    # Load measurements and tag with station
    measurements = []
    for device in devices:
        measurement = {
            'device': device_id,
            'station': station,  # NEW: Station tracking
            'dataframe': df,
            # ... other metadata
        }
        measurements.append(measurement)
    
    return measurements
```

---

## Station Comparison Features

### Cross-Station Analysis Capability

While the current implementation focuses on single-station analysis at a time, the infrastructure supports future cross-station features:

1. **Data Tagging**: All measurements tagged with station ID
2. **Separate Storage**: Station data kept in separate DataFrames
3. **Comparison Plots**: Can generate side-by-side station comparison plots

### Future Enhancement: Station Comparison Mode

Potential implementation:
```python
def compare_stations(self, device_id):
    """
    Compare same device measured on different stations
    """
    ls_data = self.load_measurements_for_station("ls", device_id)
    sunbrick_data = self.load_measurements_for_station("sunbrick", device_id)
    
    # Generate comparison plots
    fig, axes = plt.subplots(2, 2, figsize=(12, 10))
    
    # Plot 1: Light JV comparison
    axes[0, 0].plot(ls_data['light']['v'], ls_data['light']['j'], label='LS')
    axes[0, 0].plot(sunbrick_data['light']['v'], sunbrick_data['light']['j'], label='Sunbrick')
    axes[0, 0].legend()
    
    # Plot 2: Dark JV comparison
    # ... similar for other plots
```

---

## Configuration and Setup

### Team Configuration for Dual Station

Enhanced `team_config.py` example:
```python
from pathlib import Path

def get_team_paths():
    """
    Team-specific path configuration for dual-station setup
    """
    base = Path.home() / "Downloads" / "devices"
    
    return {
        'light_base': base,
        'dark_base': base,
        'stations': ['ls', 'sunbrick'],  # Available stations
        'default_station': 'ls',         # Default selection
        'config_loaded': True
    }
```

### Station-Specific Settings

Can be extended with station-specific parameters:
```python
STATION_CONFIGS = {
    'ls': {
        'default_area': 1.0,  # cm²
        'voltage_range': (-0.5, 1.0),  # V
        'compliance_current': 50e-3,   # A
    },
    'sunbrick': {
        'default_area': 0.5,  # cm²
        'voltage_range': (-0.3, 0.8),  # V
        'compliance_current': 20e-3,   # A
    }
}
```

---

## Usage Instructions for Dual-Station Setup

### Workflow for LS Station Analysis

1. **Select Station**
   - Open application
   - Go to "Data Selection" tab
   - Select "LS Station" radio button

2. **Select Data**
   - Click "Refresh Batches" (loads LS batches)
   - Select batches from LS station
   - Choose dates

3. **Run Analysis**
   - Configure output folder
   - Click "Start Analysis"
   - Results tagged as "LS Station"

### Workflow for Sunbrick Station Analysis

1. **Switch Station**
   - Select "Sunbrick Station" radio button
   - Batch list automatically refreshes

2. **Select Data**
   - Choose Sunbrick-specific batches
   - Select dates

3. **Run Analysis**
   - Same process as LS station
   - Results tagged as "Sunbrick Station"

### Analyzing Both Stations Sequentially

1. **First Station**
   - Select "LS Station"
   - Run analysis
   - Save to `Output/LS_Results/`

2. **Second Station**
   - Select "Sunbrick Station"
   - Run analysis
   - Save to `Output/Sunbrick_Results/`

3. **Manual Comparison**
   - Open both CSV files
   - Compare device parameters
   - Look for systematic differences between stations

---

## Station Data Quality Considerations

### Inter-Station Consistency Checks

Important factors when comparing stations:

1. **Calibration Differences**
   - Each station may have slightly different calibration
   - Compare reference devices measured on both
   - Document systematic offsets

2. **Environmental Conditions**
   - Temperature differences
   - Humidity variations
   - Light source spectrum differences

3. **Measurement Settings**
   - Voltage sweep rates
   - Current compliance limits
   - Integration times

### Recommended Validation Procedure

1. **Measure Reference Device**
   - Measure same device on both stations
   - Within same day if possible
   - Multiple pixels for statistics

2. **Compare Key Parameters**
   - Voc should agree within ±5 mV
   - Isc within ±2%
   - Rsh within ±10%

3. **Document Differences**
   - Record systematic offsets
   - Apply correction factors if needed
   - Update station configurations

---

## Error Handling Specific to Dual-Station

### Station Selection Validation

```python
def validate_station_selection(self):
    """
    Ensure valid station is selected and paths exist
    """
    station = self.selected_station.get()
    
    if station not in ['ls', 'sunbrick']:
        messagebox.showerror("Invalid Station", 
                           f"Unknown station: {station}")
        return False
    
    # Check if station folder exists
    station_path = self.light_base_path / station
    if not station_path.exists():
        messagebox.showerror("Station Not Found", 
                           f"Station folder not found: {station_path}")
        return False
    
    return True
```

### Missing Station Data Handling

```python
def load_measurements(self, base_path, mode):
    """
    Load measurements with graceful station fallback
    """
    station = self.selected_station.get()
    primary_path = base_path / station / mode
    
    if not primary_path.exists():
        # Try fallback station
        fallback_station = 'sunbrick' if station == 'ls' else 'ls'
        fallback_path = base_path / fallback_station / mode
        
        if fallback_path.exists():
            self.log_message(f"Warning: Using {fallback_station} data (primary not found)")
            return self.load_from_path(fallback_path)
        else:
            self.log_message(f"Error: No data found for either station")
            return []
    
    return self.load_from_path(primary_path)
```

---

## Advanced Features for Multi-Station

### 1. Station Metadata in Output CSV

Enhanced summary CSV includes station column:

```csv
device,pixel,station,analysis_date,area_cm2,voc_est,jsc,rsh_fwd,rsh_rev,rs
B25-45-S001-D3,1,ls,2025-09-16,1.0,0.85,35.2,1250,1180,2.5
B25-45-S001-D3,1,sunbrick,2025-09-17,1.0,0.84,35.5,1230,1170,2.8
```

Benefits:
- Easy filtering by station in Excel/PowerBI
- Clear traceability
- Enables automated comparison scripts

### 2. Station Color Coding in Plots

Enhanced plotting with station identification:

```python
def generate_plots_with_station(self, df, summary_rows=None):
    """
    Generate plots with station-specific colors
    """
    STATION_COLORS = {
        'ls': '#1f77b4',       # Blue
        'sunbrick': '#ff7f0e'  # Orange
    }
    
    for device in df['device'].unique():
        device_data = df[df['device'] == device]
        station = device_data['station'].iloc[0]
        color = STATION_COLORS.get(station, 'gray')
        
        # Plot with station-specific styling
        plt.plot(device_data['v'], device_data['j'], 
                color=color, label=f'{device} ({station})')
```

### 3. Automated Station Comparison Report

Generate comparative summary:

```python
def generate_station_comparison_report(self, device_id):
    """
    Create detailed comparison report for a device across stations
    """
    ls_summary = self.get_device_summary(device_id, station='ls')
    sunbrick_summary = self.get_device_summary(device_id, station='sunbrick')
    
    comparison = {
        'device': device_id,
        'voc_diff_mV': (ls_summary['voc'] - sunbrick_summary['voc']) * 1000,
        'jsc_diff_pct': (ls_summary['jsc'] - sunbrick_summary['jsc']) / sunbrick_summary['jsc'] * 100,
        'rsh_diff_pct': (ls_summary['rsh_fwd'] - sunbrick_summary['rsh_fwd']) / sunbrick_summary['rsh_fwd'] * 100,
    }
    
    return comparison
```

---

## Troubleshooting Station-Specific Issues

### Issue 1: "Station folder not found"
**Cause**: Incorrect folder structure or station selection
**Solution**:
1. Verify folder structure matches expected layout
2. Check `Downloads/devices/ls/` and `Downloads/devices/sunbrick/` exist
3. Review `team_config.py` paths
4. Try manual folder selection as fallback

### Issue 2: "No batches found for selected station"
**Cause**: No device folders in station-specific path
**Solution**:
1. Confirm data has been downloaded to correct station folder
2. Check batch naming convention (B##-##)
3. Review folder permissions
4. Try refreshing batches multiple times

### Issue 3: "Different results from same device on different stations"
**Cause**: Normal station-to-station variation or calibration differences
**Solution**:
1. Check measurement dates (device may have changed)
2. Compare environmental conditions (temperature, humidity)
3. Run reference device measurements
4. Document systematic differences
5. Consider applying correction factors

### Issue 4: "Station selection doesn't refresh data"
**Cause**: Batch list not updating when station changes
**Solution**:
1. Click "Refresh Batches" button after changing station
2. Check event binding for station radio buttons
3. Verify `on_station_change()` callback is triggered
4. Restart application if UI becomes unresponsive

---

## Migration Guide from 1.py to 2-station.py

### For Existing Users

1. **Data Organization**
   - Move data from SynologyDrive structure to Downloads/devices/
   - Create station subdirectories (ls, sunbrick)
   - Organize data by station

2. **Configuration Updates**
   - Update `team_config.py` with new paths
   - Add station configuration

3. **Workflow Adjustments**
   - Remember to select station before loading batches
   - Save results in station-specific folders
   - Use station identifier in result filenames

### For New Installations

1. **Setup Folder Structure**
   ```
   mkdir -p ~/Downloads/devices/ls/light
   mkdir -p ~/Downloads/devices/ls/dark
   mkdir -p ~/Downloads/devices/sunbrick/light
   mkdir -p ~/Downloads/devices/sunbrick/dark
   ```

2. **Install Dependencies** (same as 1.py)
   ```bash
   pip install pandas numpy matplotlib scipy tkinterdnd2
   ```

3. **Run Application**
   ```bash
   python 2-station.py
   ```

---

## Performance Considerations

### Station-Specific Optimizations

1. **Parallel Station Loading**
   - Future enhancement: load both stations simultaneously
   - Use threading for station-specific batch scanning
   - Cache station metadata for faster switching

2. **Memory Management**
   - Each station's data kept in separate memory space
   - Unload unused station data when switching
   - Implement lazy loading for large datasets

3. **UI Responsiveness**
   - Asynchronous batch scanning
   - Progress indicators for station data loading
   - Background thread for station comparison calculations

---

## Future Development Roadmap

### Short-Term Enhancements

1. **Station Auto-Detection**
   - Automatically detect available stations from folder structure
   - Dynamically generate radio buttons
   - Support for 3+ stations

2. **Station Comparison Dashboard**
   - Side-by-side device comparison view
   - Statistical summary of station differences
   - Automated calibration offset calculation

3. **Batch Station Tagging**
   - Automatically tag batches with primary station
   - Show station indicators in batch dropdown
   - Filter batches by station

### Long-Term Vision

1. **Multi-Station Simultaneous Analysis**
   - Select and analyze multiple stations at once
   - Unified output with station breakdowns
   - Cross-station correlation plots

2. **Station Performance Tracking**
   - Monitor station consistency over time
   - Track calibration drift
   - Automated recalibration alerts

3. **Cloud Integration**
   - Upload results to centralized database
   - Access station data remotely
   - Multi-user collaboration features

---

## Comparison Table: 1.py vs 2-station.py

| Feature | 1.py | 2-station.py |
|---------|------|--------------|
| Station Support | Single (Sunbrick only) | Dual (LS + Sunbrick) |
| Data Path | SynologyDrive structure | Downloads/devices structure |
| Station Selection UI | ❌ No | ✅ Yes (Radio buttons) |
| Path Configuration | Separate light/dark paths | Unified base path + station subdirs |
| Batch Scanning | Single location | Station-filtered scanning |
| Device Tracking | Device ID only | Device ID + Station ID |
| Cross-Station Compare | ❌ Not supported | ⭐ Infrastructure ready |
| Output CSV | Device, date, parameters | + Station column |
| Plot Color Coding | Standard | Station-specific colors |
| Configuration | Basic paths | Extended with station configs |

---

## Code Organization Differences

### Initialization Block Comparison

**1.py**:
```python
synology_base = user_home / "SynologyDrive" / "Rayleigh" / ...
self.light_base_path = synology_base / "1-Re-Measurements"
self.dark_base_path = synology_base / "6-Dark Jsc"
```

**2-station.py**:
```python
downloads_base = user_home / "Downloads" / "devices"
self.light_base_path = downloads_base
self.dark_base_path = downloads_base
self.selected_station = tk.StringVar(value="ls")  # NEW
```

### GUI Creation Comparison

**1.py**: 
- No station selection frame

**2-station.py**:
```python
# NEW: Station Selection Frame
station_section = tk.Frame(content_container)
station_title = tk.Label(station_section, text="🏭 Station Selection")
station_radio_frame = tk.Frame(station_section)
tk.Radiobutton(station_radio_frame, text="LS Station", ...)
tk.Radiobutton(station_radio_frame, text="Sunbrick Station", ...)
```

---

## Best Practices for Dual-Station Analysis

### 1. Consistent Naming Conventions
- Use consistent batch numbering across stations
- Include station identifier in device notes if needed
- Maintain parallel folder structures

### 2. Regular Cross-Calibration
- Measure reference devices on both stations monthly
- Document any drift or offsets
- Update correction factors as needed

### 3. Data Backup Strategy
- Back up each station's data separately
- Keep raw data and processed results
- Version control for analysis scripts

### 4. Documentation
- Log which station was used for each measurement
- Record any station-specific settings
- Document calibration dates and procedures

---

## Contact and Maintenance

### Code Maintenance for 2-station.py

Key areas to monitor:
1. **Station path resolution**: Ensure paths updated if folder structure changes
2. **Station selection state**: Verify state persistence across UI operations
3. **Batch filtering**: Check station-specific batch detection works correctly
4. **Output tagging**: Ensure station ID properly added to all results

### Testing Checklist

Before deploying updates:
- [ ] Test LS station data loading
- [ ] Test Sunbrick station data loading  
- [ ] Test station switching functionality
- [ ] Verify batch list refreshes on station change
- [ ] Check station ID appears in output CSV
- [ ] Validate station-specific plot colors
- [ ] Test with missing station data
- [ ] Verify team_config.py overrides work

---

## Summary of Key Innovations

1. **🏭 Station Selection System**: Radio button UI for choosing between measurement stations
2. **📁 Unified Path Structure**: Centralized Downloads/devices folder with station subdirectories
3. **🏷️ Station Metadata Tracking**: All measurements tagged with station identifier
4. **🔄 Dynamic Batch Filtering**: Batch list updates based on selected station
5. **📊 Infrastructure for Comparison**: Foundation for future cross-station analysis features
6. **⚙️ Flexible Configuration**: Team config supports station-specific settings
7. **🎨 Station-Aware Plotting**: Color coding and legends distinguish station data

---

**Version**: 1.0 (Dual-Station)  
**Based On**: 1.py (Single Station)  
**Last Updated**: December 2025  
**Author**: Co-op Student Development Team  

---

**End of Documentation**
