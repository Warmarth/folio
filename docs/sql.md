# Using SQL in Folio

SQL is used in two places: the **SQL playground**, for practice, and **SQL exercises**, which mentors set
and Folio checks.

## The SQL playground

Learners and mentors both have it, in the side menu. Nothing there is marked.

1. **Write your tables** in the first box, or paste them. An example is already there.
2. Press **Run tables**. Your tables appear beside the box, or under it on a phone.
3. **Write your query** in the second box. You can see the tables while you write.
4. Press **Run query**. The result appears under the tables.

Every run starts again from the tables in the first box. So if a query deletes rows, they are back the next
time.

### Using your own file

Press **Upload CSV** and choose a file. It becomes a table that you can query at once.

- The first row must hold the column names.
- It takes up to 1,000 rows. If the file has more, the first 1,000 are used and the page tells you.
- You can upload several files and query them together.
- In Excel or Google Sheets, save the sheet as CSV first.

## Setting an SQL exercise (mentors)

You don't need a picture of the tables. You type them, and learners see real tables.

1. Open **Exercises** and press **New SQL exercise**.
2. Write the title, and under Instructions write the question. For example: *List the name and price of every
   product in stock, cheapest first.*
3. Under **Tables**, type the tables and their rows. Learners see these. For example:

   ```sql
   CREATE TABLE products (name TEXT, price INTEGER, stock INTEGER);
   INSERT INTO products VALUES ('Rice', 78000, 4), ('Beans', 21000, 0), ('Palm oil', 11500, 9);
   ```
4. Under **Correct answer**, type the query that answers the question. Learners never see it.

   ```sql
   SELECT name, price FROM products WHERE stock > 0 ORDER BY price;
   ```
5. Under **Hidden rows**, copy your tables and change the rows. This catches learners who only type in the rows
   they can see.
6. Press **Try my answer**. Folio runs your query and shows the rows that learners must get.
7. If they are right, press **Save exercise**.

## What the learner sees

On one page: your question, the tables with their rows, the result their query should give, and a box for the
query.

- **Run** tries the query on the tables they can see.
- **Submit** checks it on the hidden rows too. They pass when it gives the right rows on both.

Any query that gives the right rows passes. It doesn't have to look like yours.

## Good to know

- Folio uses SQLite. Everyday SQL is the same as in Postgres, but some things that only Postgres has don't work.
- A query that runs for more than 2 seconds is stopped.
- Queries run in a small database made for that one run, so nobody can reach Folio's own data.
