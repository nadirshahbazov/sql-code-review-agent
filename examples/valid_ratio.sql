SELECT SUM(profit) / NULLIF(SUM(revenue), 0) AS margin
FROM financials;
