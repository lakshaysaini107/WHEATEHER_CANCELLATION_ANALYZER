TravClan Weather Intelligence investigates how historical check-in weather relates to hotel cancellation and no-show rates in Goa and Manali during 2024.
It analyzes 12,000 booking records from `data/hotel_bookings.csv` (1,561 clean Goa and Manali 2024 bookings after data-quality filtering).
Historical daily precipitation (`precipitation_sum`) and max temperature (`temperature_2m_max`) are fetched from the Open-Meteo ERA5 Historical Weather API.
Run the FastAPI backend (`uvicorn backend.app:app --port 8000`) and Next.js frontend (`cd frontend && npm run dev`), or run `python src/weather_analyzer.py` for offline CSVs and charts.
A left join on `(property_city, checkin_date == weather_date)` preserves all bookings even if weather data is missing, preventing silent denominator bias.
Applying uniform temperature thresholds (<=5°C, >=35°C) across tropical Goa and Himalayan Manali is a limitation because local climate baselines differ.
