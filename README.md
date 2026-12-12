# ⚡ Energy Markets Analysis Dashboard

MIBEL Market • Standalone BESS Arbitrage Analysis

**Explore the project in [energymarketanalysis.streamlit.app](https://omiemarketanalysis.streamlit.app/)**

A Streamlit application for analyzing MIBEL market historic data and calculating BESS arbitrage opportunities in that market.

-----

## 📊 Project Overview

This dashboard provides analysis tools for energy professionals, researchers, and investors interested in the Iberian electricity market (Spain and Portugal). It combines market data visualization with simple BESS arbitrage calculations to understand possible opportunities.

-----

## 🖼️ Project screenshots:

Flexible time range selection:
![date range selection](images/date_range_selection.png)

Market analysis plots:
![dashboard plots](images/dashboard_plots.png)

Arbitrage simulation results:
![arbitrage results](images/arbitrage_results.png)

Arbitrage benefits detail:
![arbitrage benefits detail](images/arbitrage_breakdown.png)

-----

## 🎯 Key Features

  * **📈 MIBEL Market Analysis:** Electricity prices monitoring and visualization for Spain and Portugal
  * **🔋 BESS Arbitrage Calculator:** Benefit calculator for BESS in arbitrage mode doing 1 or 2 cycles/day
  * **☀️ PV Plant Simulation:** PVGIS API integration for 1 MWp photovoltaic generation timeseries, captured market price calculation, capture rate, sun hour statistics, and shaded price plots
  * **📅 Flexible Time Ranges:** Totally customizable time ranges allow flexible analyses
  * **📊 Interactive Visualizations:** Plotly-powered charts and graphs to provide detailed data
  * **💰 Financial Modeling:** Degradation models, ROI calculations, and payback periods

-----

## 🔧 Technical Architecture

```
📁 src/
├── 🐍 main.py                  # Application entry point
├── ⚙️ config.py                # Configuration and styling
├── 🎨 ui_components.py         # User interface components
├── 📊 data_loader.py           # Data loading and caching
├── 🗄️ price_store.py           # Local price store (data/prices/)
├── 📈 plotting_utils.py        # Visualization functions
├── 🧮 statistics_utils.py      # Statistical calculations
├── ⚡ arbitrage_calculator.py  # Battery arbitrage algorithms
├── 📋 mibel_tab.py             # Market analysis tab
├── 🔋 arbitrage_tab.py         # Arbitrage analysis tab
└── ☀️ pv_plant_tab.py          # PV Plant simulation & captured price tab
```
-----

## ⚙️ Technology Stack

| Component | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | Streamlit | Interactive web application |
| **Data Processing** | Pandas | Data manipulation and analysis |
| **Visualizations** | Plotly | Interactive charts and graphs |
| **Market Data** | ENTSO-E Transparency Platform (primary) + MIBEL library (fallback) | Iberian electricity market data |

-----

## 📋 Features Breakdown

### 1\. MIBEL Market Analysis

  * **Price Monitoring:** Electricity prices from the Iberian market
  * **Multiple Aggregation Levels:** Hourly, daily, monthly, and yearly views
  * **Market Statistics:** Price volatility, min/max values, and trends

### 2\. Battery Arbitrage Calculator

  * **Dual Strategy Support:** 1-cycle and 2-cycle daily operations
  * **Financial Modeling:**
      * Round-trip efficiency calculations
      * Battery degradation modeling
      * ROI and payback period analysis
  * **Customizable Parameters:**
      * Battery capacity (MWh)
      * System costs (€/MWh)
      * Efficiency rates
      * Degradation per cycle

### 3\. PV Plant Simulation & Captured Price Analysis

  * **PVGIS API Integration:** Generates 1 MWp photovoltaic generation timeseries profiles based on GPS coordinates or location presets (Porto, Lisbon, Coimbra, Faro, Madrid, Seville, Barcelona, Malaga, or Custom)
  * **Captured Market Price & Capture Rate:** Computes volume-weighted average price received during solar generation hours vs. baseload price
  * **Sun Hours Metrics:** Total, average daily, maximum, and minimum sun hours over the selected period (accounting for mixed hourly and 15-minute market data resolution)
  * **Interactive Shaded Price Plot:** Visualizes hourly/15-minute market prices with transparent gold/yellow background shading highlighting active solar production hours

-----

## 💡 Business Applications

### Energy Professionals

  * **Market Analysis:** Check price patterns and volatility
  * **Investment Decisions:** Evaluate potential BESS project viability
  * **Risk Assessment:** Analyze market conditions and trends

### Researchers & Analysts

  * **Academic Research:** Market behavior studies
  * **Policy Analysis:** Help understand historical renewable integration impacts
  * **Forecasting Models:** Historical data visualization for prediction algorithms

### Investors & Developers

  * **BESS Modeling:** BESS behavior modelled with 2 different strategies
  * **Financial Modeling:** Benefits calculations based BESS conditions
  * **Market Timing:** Comparison between investment in different market periods

-----

## 🛠️ Installation & Setup

### Quick Start

```bash
# Clone the repository
git clone https://github.com/julio-d/energy_market_analysis.git

cd energy_market_analysis

# Install dependencies
# Clone the repository
git clone https://github.com/julio-d/energy_market_analysis.git

cd energy_market_analysis

# Install dependencies
pip install -r requirements.txt

# Configure the ENTSO-E API key (primary data source)
#   Create a file .streamlit/secrets.toml with:
#   ENTSOE_API_KEY = "your-entsoe-key"
#   (Request a key at https://transparency.entsoe.eu/ user settings.)

# Run the application
streamlit run main.py
```

> If ENTSO-E is unreachable or the key is missing, the app automatically
> falls back to the MIBEL library importer. The current data source is shown in a
> small caption under each plot.

### Local price store

Day-ahead prices for Spain and Portugal from 2024-01-01 onwards are kept in
the repository as monthly CSV files (`data/prices/YYYY-MM.csv`, UTC timestamps,
`ES`/`PT` columns), so most requests never touch the API:

  * **Dates held in the store:** read from the CSV files (fast).
  * **Dates before 2024:** fetched from ENTSO-E (MIBEL library as fallback).
  * **Dates after the store ends:** fetched from ENTSO-E (MIBEL library as fallback).

The app never writes to the store. To extend it (e.g. once a year), run:

```bash
python scripts/update_prices.py
```

### Dependencies

  * `streamlit>=1.28.0`
  * `pandas>=1.5.0`
  * `plotly>=5.15.0`
  * `numpy>=1.24.0`

-----

## 🔮 Future Enhancements

### Planned Features

  * **Machine Learning Integration:** Price prediction models
  * **BESS Revenue Stacking:** Simulation of new revenue sources for BESS
  * **Multi-Market Support:** Other electricity markets

### Technical Improvements

  * **Database Integration:** Faster data retrieval, reduce API dependency
  * **Microservices Architecture:** Containerized deployment

-----

## 📞 Contact & Support

  * **Email:** julioduarte92@outlook.com

-----

## 📄 License

This project is licensed under the MIT License - see the `LICENSE` file for details.

-----

Built with ❤️ for the energy transition

-----
