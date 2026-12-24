# Ask governed data a question, with open source software only

People want to put their questions to an AI assistant in plain language, instead of waiting for a report or learning SQL. The assistant finds the data, queries it, and answers in a few seconds. For a company, two worries come with it:

- **Will it tell people things they should not know?** Costs, margins, personal data, the customers of a colleague: some figures are reserved for some people. An assistant plugged into all the data could hand them to anyone who asks.
- **Will it be right?** An assistant sees tables and columns. It does not know how the house calculates a margin, what an empty cell means, or which figures are partial. It can be wrong and sound certain.

This repository is a complete, working example that addresses both, on a small fictitious company. Every component is open source and runs on one PC: [Trino](https://trino.io) queries the data and applies the access rules, [Keycloak](https://www.keycloak.org) knows who is asking, [dbt](https://www.getdbt.com) builds and describes the views. Only the language model is a service from outside.

To run it, follow [SETUP.md](SETUP.md): it starts from an empty Windows PC.

## The story

A music company sells tracks from three record labels: Blue Note, Motown and Verve. Three teams share the work, and each one publishes its data for the others:

- the **music** team publishes the catalogue: the tracks, their selling price, and what the company paid for them;
- the **sales** team publishes the invoices and the customers;
- the **analytics** team combines the two, for instance into the sales and the margin of each label.

Everybody works with this data, but not everybody may see all of it. What a track cost reveals what was negotiated with a label. Two people will help us:

- **Alice is a sales representative** (`rep_alice`). She may see the invoices of her own customers, not those of her colleagues, and never a purchase cost.
- **Her colleague is a buyer for Blue Note** (`buyer_blue`). They may see all the sales, and the cost of the Blue Note tracks, but not what was agreed with the other labels.

## One question, two answers

Both ask the same assistant, on the same data: ***"What is our margin per label?"*** The margin is the selling price minus the purchase cost, so the answer touches the sensitive part.

**Alice gets the revenue of her own customers, and no margin:**

> I can't give you margin per label: the purchase cost is hidden from your account on every sales line I can see.
>
> | Label | Units sold | Revenue | Margin |
> |---|---|---|---|
> | Blue Note | 3 | €3.87 | not available |
> | Motown | 1 | €1.29 | not available |
>
> These are probably not company-wide figures.

**The buyer gets the margin of their own label, and an explanation for the others:**

> | Label | Units sold | Revenue | Margin |
> |---|---|---|---|
> | Blue Note | 3 | €3.87 | €1.87 |
> | Verve | 3 | €2.97 | hidden |
> | Motown | 1 | €1.29 | hidden |
>
> The margins for Verve and Motown are masked for your account by the data access policy, so they're hidden, not zero.

These are real answers, shortened. The wording changes from one run to the next, the figures do not. The amounts are tiny because the example is: seven tracks and three invoices.

## Why it works

Nobody told the assistant who Alice is, or what she may see. Two things were in place before it arrived:

- **The rules follow the person.** The assistant reaches the data in the name of whoever is asking. It has no access of its own, so it cannot reveal what that person may not see.
- **The data explains itself.** The team that owns a view wrote, next to it, that an empty cost means "hidden", not "zero", and how to count and calculate.

The second point deserves attention. An empty value drops out of a sum without a word: a buyer who adds up the margins gets €1.87, when the real total is €4.07. No secret leaks and no rule is broken, but the figure is wrong, and somebody could decide on it. Protecting data is not enough, it also has to be explained.

## Architecture

```mermaid
flowchart LR
    person([person]) -- logs in --> kc[Keycloak]
    person -- asks --> claude[Claude]
    claude -- "token of the person,<br/>for the MCP server only" --> nginx --> mcp[MCP server]
    mcp -- "exchanges it for a token<br/>for Trino, same person" --> kc
    mcp -- SQL --> trino["Trino<br/>row filters, column masks"]
    trino --> lake[("Iceberg tables<br/>published views")]
    trino --> pg[("PostgreSQL<br/>raw data")]
```

| Component | Its part |
|---|---|
| **Keycloak** | The accounts and the login page. It delivers tokens that are good for one service only |
| **nginx** | One HTTPS address for the MCP server and for the page with the links |
| **MCP server** (`akko-mcp-trino`) | Gives Claude the tools to read the schema and run queries, always in the name of the person |
| **Trino** | Runs the queries and applies the rules. They hold for Claude, dbt, a BI tool and a SQL client alike |
| **PostgreSQL** | The raw data, and the catalog of the Iceberg tables |
| **dbt** | Builds, tests and describes the published views, and carries their tags |

The key idea is the **token exchange** (RFC 8693). The token that Claude holds opens the MCP server and nothing else: Trino refuses it. The MCP server trades it for a token for Trino that still names the person. Trino therefore knows who asks, and refuses that one account claims to be another.

## The data

Three data products, each with its own published schema:

| Product | Publishes | One row per |
|---|---|---|
| **music** | `iv_catalog` | track, with album, artist, label, price and cost |
| **sales** | `iv_invoices` | invoice, with its customer |
| | `iv_invoice_line` | track sold on an invoice |
| | `be_customer` | customer, with number of invoices and units bought |
| **analytics** | `iv_sales` | invoice line, with customer, track, label, price and cost |
| | `agg_sales_by_label` | record label: units sold, revenue, margin (a stored table) |

The analytics product has no data of its own: it reads the published views of the two others. The raw data in PostgreSQL is out of reach: only the account of dbt may read it through Trino.

dbt adds what a software project expects:

- **Tests** on every build: keys that are unique, values that are present, references that exist.
- **Contracts**: a view whose columns or types are not the declared ones is not published.
- **Descriptions**: what each view and column contains, written once, in `dbt/models/**/_models.yml`, next to the contract.

### The context for the assistant

A description says what a column is. An assistant that writes queries also needs to know how to count, how to calculate, and what not to do. Each product writes it next to its view, under `ai_context`, in its `_models.yml` ([analytics](dbt/models/analytics/_models.yml), [music](dbt/models/music/_models.yml), [sales](dbt/models/sales/_models.yml)). For instance on `iv_sales`, shortened:

```yaml
config:
  meta:
    ai_context:
      grain: "One row per invoice line. Count invoices with COUNT(DISTINCT invoice_id)."
      business_rules: "Margin = quantity * (unit_price - cost_price)."
      caveats: "A NULL cost_price means that the cost is masked for the current user, not that it is zero."
      prefer_instead: "For the margin per record label over all customers, use agg_sales_by_label."
```

| Kind | Answers |
|---|---|
| `grain` | What is one row, and how to count without counting twice? |
| `business_rules` | How does the house calculate this figure? |
| `caveats` | What could be misread, or is missing? |
| `prefer_instead` | When is another view the better choice? |

`./demo.sh build` writes these texts, with the descriptions, to `build/context.json`, and the MCP server gives them to the assistant. Trino itself only receives the descriptions of the views and columns, so a SQL client connected to Trino does not show the `ai_context`.

To change a text, edit the `_models.yml`, then run `./demo.sh build`. Never write a confidential value there: these texts are sent to the provider of the language model.

## Security

### Declared, not clicked

A product says *"this column is a cost"*. The governance says *"a cost is masked like this"*. The tag is the only point of contact, and neither needs to know the other.

1. Columns and views carry tags in `dbt/models/**/_models.yml`: `class_*` says what the data is, `scope_*` which key decides what a person sees.
2. `governance/policies.yml` says who sees what, by role and by tag. It names no table and no column.
3. `governance/generate_rules.py` reads both and writes the access rules of Trino, which reloads them within 5 seconds. Any doubt is an error, and the previous rules stay.

### The rules

| Policy | Effect |
|---|---|
| `cost_default_deny` | The cost, and the margin that gives it away, are masked for everyone but the buyers. A role created tomorrow is covered at once |
| `buyer_cost_mask` | A buyer sees the cost of their own labels only |
| `salesrep_own_customers` | A sales representative sees the rows of their own customers only |
| `mask_pii` | E-mail addresses are masked for everyone but customer support |
| `deny_confidential_analyst` | The detail of the sales is refused to the analysts |
| `deny_totals_salesrep` | Totals over all customers are refused to the sales representatives |

### Who sees what

| Login | Role | Sees |
|---|---|---|
| `buyer_blue` | buyer | all sales, the cost of Blue Note only |
| `buyer_red` | buyer | all sales, the cost of Motown only |
| `rep_alice` | sales representative | the invoices of two customers, no cost |
| `rep_ben` | sales representative | the invoices of one customer, no cost |
| `analyst_bob` | analyst | the totals per label, no cost, no e-mail, no detail |
| `support_sarah` | customer support | the e-mails in clear, no cost |
| `lead_dana` | analyst and customer support | the e-mails in clear, no cost, no detail |

`./demo.sh verify` checks all of this with the token of each account: 50 checks. They include attempts to get around the rules: guessing a cost with a filter, statistics, files and past versions of a table, a private copy, reading the queries of somebody else, claiming to be somebody else, using a token on the wrong service.

### Where to find the rules

New to Trino? Its web interface shows the queries that ran, not the rules. The rules are files:

| What you look for | File |
|---|---|
| Who sees what: roles, users, policies. **Start here** | [`governance/policies.yml`](governance/policies.yml) |
| Which column is sensitive | `_models.yml` of each product, for instance [analytics](dbt/models/analytics/_models.yml) |
| Which labels a buyer manages, which customers a sales representative has | [`data/buyer_label.csv`](data/buyer_label.csv), [`data/salesrep_customer.csv`](data/salesrep_customer.csv) |
| What Trino really applies | `build/rules.json` and `build/groups.txt`, written by `./demo.sh build`: read them, never edit them |

### How to read a rule

This is what `build/rules.json` holds for the sales representatives on the view `iv_sales`, shortened:

```json
{
  "group": "roles_sales_rep",
  "schema": "chinook_analytics",
  "table": "iv_sales",
  "privileges": ["SELECT"],
  "filter": "(customer_id IN (SELECT customer_id FROM source.security.salesrep_customer WHERE username = current_user))",
  "columns": [{"name": "cost_price", "mask": "CASE WHEN (false) THEN cost_price END"}]
}
```

- **`filter` removes rows.** `current_user` is the person who asks, so they only get the rows of their own customers.
- **`mask` empties a column.** The condition is always false here, so the cost is always empty. For a buyer it is `label_id IN (SELECT label_id FROM source.security.buyer_label WHERE username = current_user)`: the cost shows for their own labels only.
- **`"privileges": []` refuses the view.** That is what the analysts get on `iv_sales`.

### Change a rule

Edit `governance/policies.yml`, then run `./demo.sh build`. To see the effect, ask the same question as two people:

```bash
python ask.py "What is our margin per label?" --as rep_alice buyer_blue
```

`./demo.sh verify` compares every answer with the expected one, so a rule changed on purpose makes some checks fail: update the expected answers in `verify.py`.

## Lessons worth keeping

- **A calculated column can give a masked one away.** Revenue minus margin is the cost. The margin therefore carries the tag of the cost.
- **A row filter only works where its key is published.** Invoice lines without the customer could not be filtered. The view publishes `customer_id`, with its tag. In a total the customer is gone, so the view is refused as a whole.
- **Tags do not travel from a view to the next.** A Trino view reads its tables with the rights of its owner, so each published view repeats the tags. The generator stops when one is missing, by column name. **A confidential column that is renamed, or used in a calculation, is not detected**: a reviewer has to check it.
- **An undeclared column is visible to everyone who can read the view.** Trino hides only what a rule names. Measured: the cost, published again under another name, was read in clear. The dbt contracts now stop the build before such a view is published.
- **The first matching rule wins.** Trino does not combine rules. The generator writes one group per combination of roles in use, with the policies already combined.
- **Rules first, data second.** The rules are loaded before dbt publishes, so a new confidential column is never visible, not even for a moment.

## Limits

- This is a demo for one PC, not a production setup. The tables are local files, and performance was not measured.
- The MCP server is a young beta project and has not been audited. Review it, or replace it, before any real use.
- When a value is hidden, the assistant sees an empty value. It relies on the text written next to the view to explain it.
- The question, and the rows it returns, are sent to the provider of the language model.
- No long-lived token is offered: after about 30 minutes without use, Claude asks for a new login.
- `demo.sh`, dbt and `verify.py` log in with a password, through another client whose tokens the MCP server refuses.

## Repository layout

| Path | Holds |
|---|---|
| `setup.sh`, `demo.sh` | install; start, build, verify, stop |
| `data/` | the raw data, as CSV files |
| `dbt/` | the views of the three products, their tests, descriptions and tags |
| `governance/` | the policies, and the program that turns them into the rules of Trino |
| `config/` | Trino, Keycloak, PostgreSQL, nginx |
| `ask.py`, `login.py` | ask a question as one or several people |
| `verify.py`, `fake_browser.py` | the checks |
| `links.html` | the page with all the addresses |
| `build/` | passwords, certificates, generated rules; never in git |
