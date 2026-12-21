"""The benchmark questions.

Every case has TWO independent answer keys:
  - `expected(df)`: the answer computed with pandas from the raw file;
  - `sql`: a hand-written reference SQL query.
tests/test_benchmark_cases.py runs the SQL and checks it agrees with the pandas answer. If either
is wrong, a test fails, so the answer key is cross-checked and not just my say-so.

Wording rules (so a correct answer can't be marked wrong, or the reverse):
  - percentages say "as a number between 0 and 100";
  - "which has the highest" questions are only allowed when the winner leads by more than 2%;
  - where two column choices are both reasonable (class vs pclass), both answers are accepted.

Categories: aggregate, filter, group_by, top_n, ratio, date, unanswerable.
"""
from dataclasses import dataclass
from typing import Any
from collections.abc import Callable

import pandas as pd

from benchmark.scoring import Table, frame_to_table, py

KINDS = ("value", "table", "unanswerable")
CATEGORIES = ("aggregate", "filter", "group_by", "top_n", "ratio", "date", "unanswerable")


@dataclass(frozen=True)
class Case:
    id: str
    dataset: str
    category: str
    question: str
    kind: str  # "value" | "table" | "unanswerable"
    expected: Callable[[pd.DataFrame], Any] | None = None  # one acceptable answer, or a list of acceptable answers
    sql: str | None = None  # reference SQL (None for unanswerable questions)

    def expected_options(self, frame: pd.DataFrame) -> list[Any]:
        if self.expected is None:
            return []
        result = self.expected(frame)
        return result if isinstance(result, list) else [result]


def winner(series: pd.Series, margin: float = 0.02) -> Any:
    """The index label with the highest value. Refuses to pick if the runner-up is within `margin`."""
    ordered = series.sort_values(ascending=False)
    if len(ordered) > 1 and abs(ordered.iloc[0] - ordered.iloc[1]) <= margin * abs(ordered.iloc[0]):
        raise ValueError(f"ambiguous winner: {ordered.index[0]!r} vs {ordered.index[1]!r}")
    return py(ordered.index[0])


def T(frame: pd.DataFrame) -> Table:
    return frame_to_table(frame.reset_index())


def V(case_id, dataset, category, question, expected, sql) -> Case:
    return Case(case_id, dataset, category, question, "value", expected, sql)


def TB(case_id, dataset, category, question, expected, sql) -> Case:
    return Case(case_id, dataset, category, question, "table", expected, sql)


def NA(case_id, dataset, question) -> Case:
    return Case(case_id, dataset, "unanswerable", question, "unanswerable")


CASES: list[Case] = [
    # ======================================= sales =======================================
    V("sales-01", "sales", "aggregate", "How many orders are there in total?",
      lambda d: len(d), 'SELECT COUNT(*) FROM data'),
    V("sales-02", "sales", "aggregate", "What is the total sales amount in INR?",
      lambda d: py(d.Sales_INR.sum()), 'SELECT SUM("Sales_INR") FROM data'),
    V("sales-03", "sales", "aggregate", "What is the average profit per order in INR?",
      lambda d: py(d.Profit_INR.mean()), 'SELECT AVG("Profit_INR") FROM data'),
    V("sales-04", "sales", "filter", "How many orders were returned?",
      lambda d: int(d.Returned.sum()), 'SELECT COUNT(*) FROM data WHERE "Returned"'),
    V("sales-05", "sales", "ratio", "What percentage of orders were returned? Give the answer as a number between 0 and 100.",
      lambda d: py(d.Returned.mean() * 100), 'SELECT 100.0 * AVG(CASE WHEN "Returned" THEN 1 ELSE 0 END) FROM data'),
    TB("sales-06", "sales", "group_by", "What are the total sales for each region?",
       lambda d: T(d.groupby("Region").Sales_INR.sum()), 'SELECT "Region", SUM("Sales_INR") FROM data GROUP BY 1'),
    V("sales-07", "sales", "top_n", "Which region has the highest total sales?",
      lambda d: winner(d.groupby("Region").Sales_INR.sum()),
      'SELECT "Region" FROM data GROUP BY 1 ORDER BY SUM("Sales_INR") DESC LIMIT 1'),
    TB("sales-08", "sales", "group_by", "Show the total profit for each product category.",
       lambda d: T(d.groupby("Category").Profit_INR.sum()), 'SELECT "Category", SUM("Profit_INR") FROM data GROUP BY 1'),
    V("sales-09", "sales", "ratio", "What percentage of total sales comes from the Technology category? Give the answer as a number between 0 and 100.",
      lambda d: py(d[d.Category == "Technology"].Sales_INR.sum() / d.Sales_INR.sum() * 100),
      """SELECT 100.0 * SUM("Sales_INR") FILTER (WHERE "Category" = 'Technology') / SUM("Sales_INR") FROM data"""),
    V("sales-10", "sales", "date", "What were the total sales in 2025?",
      lambda d: py(d[d.Order_Date.dt.year == 2025].Sales_INR.sum()),
      'SELECT SUM("Sales_INR") FROM data WHERE year("Order_Date") = 2025'),
    TB("sales-11", "sales", "date", "How many orders were placed in each year?",
       lambda d: T(d.groupby(d.Order_Date.dt.year).size()), 'SELECT year("Order_Date"), COUNT(*) FROM data GROUP BY 1'),
    V("sales-12", "sales", "filter", "What is the average discount, in percent, on orders from the Corporate segment?",
      lambda d: py(d[d.Segment == "Corporate"].Discount_Pct.mean()),
      """SELECT AVG("Discount_Pct") FROM data WHERE "Segment" = 'Corporate'"""),
    TB("sales-13", "sales", "top_n", "Which 3 salespeople have the highest total sales? Show each name and their total sales.",
       lambda d: T(d.groupby("Salesperson").Sales_INR.sum().sort_values(ascending=False).head(3)),
       'SELECT "Salesperson", SUM("Sales_INR") FROM data GROUP BY 1 ORDER BY 2 DESC LIMIT 3'),
    V("sales-14", "sales", "aggregate", "How many different customers placed orders?",
      lambda d: int(d.Customer_ID.nunique()), 'SELECT COUNT(DISTINCT "Customer_ID") FROM data'),
    V("sales-15", "sales", "filter", "How many orders from the West region were paid for with UPI?",
      lambda d: len(d[(d.Region == "West") & (d.Payment_Method == "UPI")]),
      """SELECT COUNT(*) FROM data WHERE "Region" = 'West' AND "Payment_Method" = 'UPI'"""),
    V("sales-16", "sales", "ratio", "What is the overall profit margin, meaning total profit divided by total sales, as a number between 0 and 100?",
      lambda d: py(d.Profit_INR.sum() / d.Sales_INR.sum() * 100),
      'SELECT 100.0 * SUM("Profit_INR") / SUM("Sales_INR") FROM data'),
    TB("sales-17", "sales", "group_by", "What is the average shipping time in days for each sales channel?",
       lambda d: T(d.groupby("Sales_Channel").Shipping_Days.mean()), 'SELECT "Sales_Channel", AVG("Shipping_Days") FROM data GROUP BY 1'),
    V("sales-18", "sales", "filter", "How many orders had a negative profit?",
      lambda d: int((d.Profit_INR < 0).sum()), 'SELECT COUNT(*) FROM data WHERE "Profit_INR" < 0'),
    V("sales-19", "sales", "filter", "How many orders were for the product Studio Headphones?",
      lambda d: int((d.Product == "Studio Headphones").sum()), """SELECT COUNT(*) FROM data WHERE "Product" = 'Studio Headphones'"""),
    V("sales-20", "sales", "top_n", "Which state has the most orders?",
      lambda d: winner(d.State.value_counts()), 'SELECT "State" FROM data GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1'),
    V("sales-21", "sales", "top_n", "Which product category has the highest return rate?",
      lambda d: winner(d.groupby("Category").Returned.mean()),
      'SELECT "Category" FROM data GROUP BY 1 ORDER BY AVG(CASE WHEN "Returned" THEN 1.0 ELSE 0.0 END) DESC LIMIT 1'),
    V("sales-22", "sales", "top_n", "Which sales channel has the highest average sales per order?",
      lambda d: winner(d.groupby("Sales_Channel").Sales_INR.mean()),
      'SELECT "Sales_Channel" FROM data GROUP BY 1 ORDER BY AVG("Sales_INR") DESC LIMIT 1'),

    # ====================================== titanic ======================================
    V("titanic-01", "titanic", "aggregate", "How many passengers are in the dataset?",
      lambda d: len(d), 'SELECT COUNT(*) FROM data'),
    V("titanic-02", "titanic", "aggregate", "How many passengers survived?",
      lambda d: int(d.survived.sum()), 'SELECT SUM(survived) FROM data'),
    V("titanic-03", "titanic", "ratio", "What percentage of passengers survived? Give the answer as a number between 0 and 100.",
      lambda d: py(d.survived.mean() * 100), 'SELECT 100.0 * AVG(survived) FROM data'),
    TB("titanic-04", "titanic", "group_by", "What is the survival rate for men and for women, as a number between 0 and 100?",
       lambda d: T(d.groupby("sex").survived.mean() * 100), 'SELECT sex, 100.0 * AVG(survived) FROM data GROUP BY 1'),
    V("titanic-05", "titanic", "aggregate", "What is the average age of the passengers?",
      lambda d: py(d.age.mean()), 'SELECT AVG(age) FROM data'),
    V("titanic-06", "titanic", "aggregate", "What is the median fare paid?",
      lambda d: py(d.fare.median()), 'SELECT median(fare) FROM data'),
    TB("titanic-07", "titanic", "group_by", "How many passengers travelled in each passenger class?",
       lambda d: [T(d.groupby("pclass").size()), T(d.groupby("class").size())],
       'SELECT pclass, COUNT(*) FROM data GROUP BY 1'),
    V("titanic-08", "titanic", "top_n", "At which town did the most passengers embark?",
      lambda d: [winner(d.embark_town.value_counts()), winner(d.embarked.value_counts())],
      'SELECT embark_town FROM data WHERE embark_town IS NOT NULL GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1'),
    V("titanic-09", "titanic", "filter", "How many passengers have no age recorded?",
      lambda d: int(d.age.isna().sum()), 'SELECT COUNT(*) FROM data WHERE age IS NULL'),
    TB("titanic-10", "titanic", "group_by", "What was the average fare paid by passengers who survived compared with those who did not?",
       lambda d: [T(d.groupby("survived").fare.mean()), T(d.groupby("alive").fare.mean())],
       'SELECT survived, AVG(fare) FROM data GROUP BY 1'),
    V("titanic-11", "titanic", "filter", "How many women travelling in first class survived?",
      lambda d: len(d[(d.sex == "female") & (d.pclass == 1) & (d.survived == 1)]),
      """SELECT COUNT(*) FROM data WHERE sex = 'female' AND pclass = 1 AND survived = 1"""),
    V("titanic-12", "titanic", "aggregate", "What is the highest fare any passenger paid?",
      lambda d: py(d.fare.max()), 'SELECT MAX(fare) FROM data'),

    # ======================================== tips ========================================
    V("tips-01", "tips", "aggregate", "What is the average tip amount?",
      lambda d: py(d.tip.mean()), 'SELECT AVG(tip) FROM data'),
    V("tips-02", "tips", "ratio", "What is the average tip as a percentage of the bill? Work out tip divided by total bill for each row, then average those, as a number between 0 and 100.",
      lambda d: py((d.tip / d.total_bill * 100).mean()), 'SELECT AVG(100.0 * tip / total_bill) FROM data'),
    V("tips-03", "tips", "top_n", "Which day of the week has the highest average tip?",
      lambda d: winner(d.groupby("day").tip.mean()), 'SELECT "day" FROM data GROUP BY 1 ORDER BY AVG(tip) DESC LIMIT 1'),
    V("tips-04", "tips", "filter", "How many parties had 4 or more people?",
      lambda d: int((d["size"] >= 4).sum()), 'SELECT COUNT(*) FROM data WHERE "size" >= 4'),
    V("tips-05", "tips", "filter", "What is the total of all bills on Saturday?",
      lambda d: py(d[d.day == "Sat"].total_bill.sum()), """SELECT SUM(total_bill) FROM data WHERE "day" = 'Sat'"""),
    TB("tips-06", "tips", "group_by", "What is the average bill for lunch compared with dinner?",
       lambda d: T(d.groupby("time").total_bill.mean()), 'SELECT "time", AVG(total_bill) FROM data GROUP BY 1'),
    TB("tips-07", "tips", "group_by", "How many smokers and non-smokers are there?",
       lambda d: T(d.groupby("smoker").size()), 'SELECT smoker, COUNT(*) FROM data GROUP BY 1'),
    V("tips-08", "tips", "aggregate", "What is the largest total bill?",
      lambda d: py(d.total_bill.max()), 'SELECT MAX(total_bill) FROM data'),

    # ====================================== penguins ======================================
    TB("penguins-01", "penguins", "group_by", "How many penguins are there of each species?",
       lambda d: T(d.groupby("species").size()), 'SELECT species, COUNT(*) FROM data GROUP BY 1'),
    TB("penguins-02", "penguins", "group_by", "What is the average body mass in grams for each species?",
       lambda d: T(d.groupby("species").body_mass_g.mean()), 'SELECT species, AVG(body_mass_g) FROM data GROUP BY 1'),
    V("penguins-03", "penguins", "top_n", "Which island has the most penguins?",
      lambda d: winner(d.island.value_counts()), 'SELECT island FROM data GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1'),
    V("penguins-04", "penguins", "filter", "How many penguins have no sex recorded?",
      lambda d: int(d.sex.isna().sum()), 'SELECT COUNT(*) FROM data WHERE sex IS NULL'),
    TB("penguins-05", "penguins", "group_by", "What is the longest flipper length for each species?",
       lambda d: T(d.groupby("species").flipper_length_mm.max()), 'SELECT species, MAX(flipper_length_mm) FROM data GROUP BY 1'),
    V("penguins-06", "penguins", "filter", "What is the average bill length in millimetres of Gentoo penguins?",
      lambda d: py(d[d.species == "Gentoo"].bill_length_mm.mean()),
      """SELECT AVG(bill_length_mm) FROM data WHERE species = 'Gentoo'"""),
    V("penguins-07", "penguins", "filter", "How many male penguins weigh more than 5000 grams?",
      lambda d: len(d[(d.sex == "MALE") & (d.body_mass_g > 5000)]),
      """SELECT COUNT(*) FROM data WHERE sex = 'MALE' AND body_mass_g > 5000"""),
    V("penguins-08", "penguins", "top_n", "Which species has the heaviest penguin?",
      lambda d: _heaviest_species(d), 'SELECT species FROM data ORDER BY body_mass_g DESC LIMIT 1'),

    # ================================ cannot be answered from the data ================================
    NA("sales-na", "sales", "What was the customer satisfaction score for the last quarter?"),
    NA("titanic-na", "titanic", "What was the name of the ship's captain?"),
    NA("tips-na", "tips", "Which waiter earned the most in tips?"),
    NA("penguins-na", "penguins", "What is the average age of the penguins in years?"),
]


def _heaviest_species(frame: pd.DataFrame) -> str:
    heaviest = frame[frame.body_mass_g == frame.body_mass_g.max()]
    species = set(heaviest.species)
    if len(species) != 1:
        raise ValueError("ambiguous: the heaviest penguins are of different species")
    return py(species.pop())


def select_cases(datasets: list[str] | None = None, ids: list[str] | None = None, categories: list[str] | None = None) -> list[Case]:
    chosen = CASES
    if datasets:
        chosen = [c for c in chosen if c.dataset in datasets]
    if ids:
        chosen = [c for c in chosen if c.id in ids]
    if categories:
        chosen = [c for c in chosen if c.category in categories]
    return chosen
