import os
from io import BytesIO

from flask import Flask, render_template, request, send_file, redirect, url_for, flash
from werkzeug.utils import secure_filename
from google import genai

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}
TYPE_OPTIONS = [
    "Expense",
    "Income",
    "Investment",
    "Transfer",
]
CATEGORY_OPTIONS = [
    "Food & Beverage",
    "Investment",
    "Transfer",
    "Transportation",
    "Bills",
    "Travel",
    "Salary",
    "Rent", 
    "Entertainment",
    "Shopping",
    "Grocery",
    "Family",
    "Healthcare",
    "Other",
    "Car Mortgage",
    "Social events",
]


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-secret-key")

    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GOOGLE_API_KEY environment variable is not set. "
            "Please export your Gemini API key before running the app."
        )

    client = genai.Client(api_key=api_key)

    @app.route("/", methods=["GET", "POST"])
    def index():
        if request.method == "POST":
            if "statement" not in request.files:
                flash("No file part in the request.")
                return redirect(request.url)

            file = request.files["statement"]

            if file.filename == "":
                flash("No file selected.")
                return redirect(request.url)

            if not allowed_file(file.filename):
                flash(
                    f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
                )
                return redirect(request.url)

            filename = secure_filename(file.filename)
            file_bytes = file.read()

            # Read user-provided CSV schema (header row). Fallback to default if empty.
            raw_schema = (request.form.get("schema") or "").strip()
            if not raw_schema:
                schema_header = "date,description,amount,currency,category"
            else:
                # Normalize spaces around commas but otherwise keep user’s schema as-is.
                parts = [p.strip() for p in raw_schema.split(",") if p.strip()]
                if not parts:
                    schema_header = "date,description,amount,currency,category"
                else:
                    schema_header = ",".join(parts)

            infer_types = request.form.get("infer_types") == "on"

            # Ask Gemini to extract transactions and format as CSV using the chosen schema.
            prompt = (
                "You are a financial data extraction assistant. "
                "From the attached bank or credit card statement image or PDF, "
                "extract all transaction rows and return ONLY a CSV file with header row.\n\n"
                f"Use this exact CSV header and column order:\n{schema_header}\n\n"
                "The first row MUST be exactly this header.\n"
                "If any text on the statement (such as merchant names, descriptions, notes, or "
                "categories) is not in English, translate it into natural English in the CSV output. "
                "Dates and numeric values should NOT be translated, only text fields.\n\n"
                "Return ONLY raw CSV text, no explanations, code fences, or commentary. "
                "Do not add extra columns or reorder them. If you are unsure of a value for any "
                "column in a row, leave that cell empty but keep the column and commas."
            )

            if infer_types:
                prompt += (
                    "\n\nWhen the CSV schema includes columns named 'type' or 'category', "
                    "infer values using the following controlled vocabularies:\n"
                    f"Types: {', '.join(TYPE_OPTIONS)}\n"
                    f"Categories: {', '.join(CATEGORY_OPTIONS)}\n"
                    "- Only label a transaction as Transfer if it is clearly a transfer of money "
                    "between two bank or brokerage accounts owned by the SAME person (same account "
                    "holder name on both sides). Examples: moving money between checking and savings "
                    "for the same person, or between two of their own investment accounts.\n"
                    "- If the payment is to a merchant, company, biller, credit card, another person, "
                    "or any account with a different owner name, it is NOT a Transfer. In those "
                    "cases, choose the most appropriate non-Transfer type and category.\n"
                    "- If you cannot confidently determine a type or category, leave that cell blank.\n"
                )

            try:
                # Note: mime type guessing is simplistic; you can improve as needed.
                ext = filename.rsplit(".", 1)[1].lower()
                if ext in {"png", "jpg", "jpeg", "webp"}:
                    mime_type = f"image/{'jpeg' if ext in {'jpg', 'jpeg'} else ext}"
                elif ext == "pdf":
                    mime_type = "application/pdf"
                else:
                    mime_type = "application/octet-stream"

                # Send prompt + image/PDF as inline data to Gemini.
                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=[
                        prompt,
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": file_bytes,
                            }
                        },
                    ],
                )

                csv_text = response.text or ""
                if not csv_text.strip():
                    flash("The AI did not return any CSV content. Please try another file.")
                    return redirect(request.url)

                csv_io = BytesIO(csv_text.encode("utf-8"))
                csv_io.seek(0)

                download_name = f"transactions_{os.path.splitext(filename)[0]}.csv"
                return send_file(
                    csv_io,
                    mimetype="text/csv",
                    as_attachment=True,
                    download_name=download_name,
                )

            except Exception as e:
                # Log full error server-side, show a compact message in the UI.
                print("Error processing file with Gemini:", repr(e))
                flash(
                    "Error processing file with Gemini. Please check your API key and file type, "
                    "or try again with a clearer statement image/PDF."
                )
                return redirect(request.url)

        return render_template("index.html")

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, host="0.0.0.0", port=8000)


