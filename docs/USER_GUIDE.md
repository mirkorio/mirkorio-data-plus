# Mirkorio Data + user guide

This walkthrough showcases the app with the provided Bicol Computer Parts Company workbook. The screenshots display aggregated results and detected field names only; they do not show worksheet rows or customer IDs. The workbook itself is not included in this repository. For a safe practice file, use the optional [synthetic sales CSV](sample-data/synthetic-sales.csv).

> **Privacy:** The hosted app is public and temporarily keeps uploaded data in service memory. Upload only data you are permitted to share; never upload personal, confidential, regulated, or otherwise sensitive information. If Gemini is configured, it receives the business question and bounded computed summaries, which may include category labels, but not full spreadsheet rows.

## 1. Describe the question and choose a workbook

![Dataset setup with a business question and spreadsheet upload control](screenshots/01-start-analysis.png)

1. Enter a specific question. The example asks which product categories and branches contribute most to sales and profit, and how results trend over time.
2. Choose a `.csv` or `.xlsx` file, or drop it into the upload area. XLSX uploads analyze the first worksheet.
3. Select **Review dataset**.

Uploads are limited to 100 MB, 50,000 rows, and 100 columns.

## 2. Review data quality before analysis

![Data quality review for the 5,000-row workbook](screenshots/02-review-dataset.png)

Review the detected row and column counts, duplicate and missing-value totals, potential outlier count, and inferred field types. For this workbook, the app detected 5,000 rows, 17 columns, no duplicate rows, no missing values, and 1,991 potential outlier cells. Potential outliers are review flags, not automatic errors.

The workbook is marked ready to analyze as-is, with no cleaning suggestions. If another dataset has suggested cleaning actions, select only the changes you want; they apply to the service's working copy and do not modify the uploaded file.

## 3. Read the dashboard summary and measures

![Dashboard with filters, computed KPIs, measures, and report download](screenshots/03-results-dashboard.png)

The dashboard summarizes the uploaded data with computed KPIs and measures. In this example, it analyzes 5,000 records, finds six numeric measures and five date trends, and reports total Sales Amount of 100,397,500 and Profit of 17,332,100. Use **More measures** to choose which measure cards to show; hide choices apply for the current dashboard session. Use the **Filters** panel to narrow results by date or category, then apply or clear the selections.

The dashboard also includes calculation explanations, an adjustable chart palette, and **Download report**. Open **Settings** in the header to change the theme mode or accent color; these preferences are saved in the browser. The PDF reflects the current filters and visible report visuals. The worksheet viewer is paginated; open it only when you need to inspect source rows.

## 4. Compare trends and category breakdowns

![Computed sales by product category with chart controls and dashboard filters](screenshots/04-visual-analysis.png)

Charts are computed from the uploaded workbook, not illustrative sample data. This sales breakdown shows GPU as the largest product-category total. Use each chart's visual-type, color, visibility, and layout controls to tailor the dashboard; the left-side filters can update the results for a selected period or branch.

## 5. Review AI-assisted insights

![Executive summary and evidence-led observations, opportunities, risks, and recommendations](screenshots/05-ai-insights.png)

When Gemini is configured, the app can summarize computed evidence as observations, opportunities, risks, and recommended next steps. In this example, it calls out GPU sales and profit, customer-type and branch contributions, and outlier flags. Treat AI text as guidance: verify recommendations against the computed values and your business context.

AI is optional. If Gemini is unavailable, computed measures and charts remain available; the AI section reports the error and can be retried.

## 6. Ask a follow-up question

![Follow-up question controls scoped to the analyzed workbook](screenshots/06-follow-up.png)

Use the suggested prompts or ask about a measure, time trend, or segment shown in the analysis. Responses use the analysis and computed aggregates rather than raw spreadsheet rows. Active dashboard filters are reflected in the follow-up scope.

## Run locally

The [README](../README.md) contains complete setup and deployment steps. In brief, install Node.js 20.9+ and Python 3.12+, install the frontend and analytics dependencies, then run `npm run dev` from the repository root. Add `GEMINI_API_KEY` to `services/analytics/.env` only if you want AI features. The app defaults to a local analytics API at `http://localhost:8000` in development.

## Troubleshooting

- **The app cannot reach analytics:** Start both services with `npm run dev`; check that port 8000 is available and the health endpoint starts successfully.
- **The file is rejected:** Confirm it is a valid CSV/XLSX, uses the first worksheet for XLSX, and is within the documented row, column, and size limits.
- **AI insights are unavailable:** Check the analytics service's Gemini key/model configuration, network access, and provider quota. The regular analysis does not require Gemini.
- **An analysis has expired:** Sessions expire after 60 minutes of inactivity or when the analytics service restarts. Upload the dataset again to continue.
- **A PDF cannot be downloaded:** Retry after the dashboard finishes updating; reports are generated by the analytics service for the current filter and visible-chart selection.
