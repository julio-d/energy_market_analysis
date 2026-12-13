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
  * **🔁 mFRR Balancing Market:** MARI mFRR price vs day-ahead, upward/downward signal, hour-of-day heatmaps and offered bid depth for Spain and Portugal
  * **⚖️ aFRR Balancing Market:** Upward/downward aFRR energy prices vs day-ahead, activated energy, capacity band prices and the band revenue of 1 MW for Spain and Portugal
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
├── 🗄️ balancing_common.py      # ENTSO-E balancing parser + monthly CSV store
├── 🗄️ mfrr_store.py            # Local mFRR store (data/mfrr/)
├── 🗄️ afrr_store.py            # Local aFRR store (data/afrr/)
├── 📈 plotting_utils.py        # Visualization functions
├── 🧮 statistics_utils.py      # Statistical calculations
├── ⚡ arbitrage_calculator.py  # Battery arbitrage algorithms
├── 📋 mibel_tab.py             # Market analysis tab
├── 🔋 arbitrage_tab.py         # Arbitrage analysis tab
├── ☀️ pv_plant_tab.py          # PV Plant simulation & captured price tab
├── 🔁 mfrr_tab.py              # mFRR balancing market tab
└── ⚖️ afrr_tab.py              # aFRR balancing market tab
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

### 4\. mFRR Balancing Market

  * **MARI Price vs Day-Ahead:** 15-min mFRR price (ENTSO-E 17.1.F, scheduled activation) against the day-ahead price, with the spread shown below
  * **Upward / Downward Signal:** ENTSO-E publishes one MARI price for both directions and no activated mFRR volumes for ES/PT, so the direction is read from the spread (mFRR above day-ahead = upward, below = downward)
  * **Hour-of-Day Heatmaps:** Average spread, share of upward quarter-hours or average mFRR price by hour and month
  * **Spread Distribution:** Hours per 10 €/MWh spread bin
  * **Offered Bid Depth:** Upward and downward mFRR energy offered by BSPs (ENTSO-E 12.3.E), over time and by hour of day
  * **Local Store:** `data/mfrr/` holds the data since MARI go-live (PT: March 2024, ES: December 2024), refreshed with `python scripts/update_prices.py`

### 5\. aFRR Balancing Market

  * **Energy Prices vs Day-Ahead:** Separate upward and downward 15-min aFRR energy prices (ENTSO-E 17.1.F) against the day-ahead price, with the activated energy in each direction below
  * **Hour-of-Day Heatmaps:** Net activation (up − down), upward/downward energy price or band price by hour and month
  * **Activated Energy:** Activated aFRR energy per direction (ENTSO-E 12.3.E) and utilisation (activated ÷ offered) by hour of day
  * **Capacity Band:** Contracted band MW and price (€/MW/h, ENTSO-E 17.1.B/C) per direction, hourly profile, and the cumulative band revenue of 1 MW
  * **Data Gaps:** ENTSO-E has no aFRR energy prices for Portugal from 14 March 2024 to 16 November 2025; Spain switched to the PICASSO-era local price on 17 June 2025
  * **Local Store:** `data/afrr/` holds the data since January 2024, refreshed with `python scripts/update_prices.py` (or `--only afrr`)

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
