# Manual Testing Checklist

Use a fresh local SQLite database and a demo-only account. Record actual results and screenshots during your own test run.

| ID | Test | Expected result | Result / evidence |
|---|---|---|---|
| TC-01 | Open `/` | Home page and sample movie cards load | To be completed |
| TC-02 | Search a movie title | Matching title(s) are shown | To be completed |
| TC-03 | Filter by city | Movies for selected city are shown | To be completed |
| TC-04 | Filter by genre | Movies for selected genre are shown | To be completed |
| TC-05 | Register with valid demo details | Account is created and user is signed in | To be completed |
| TC-06 | Register with invalid Indian phone number | Validation message is displayed | To be completed |
| TC-07 | Log out and log in | Valid credentials restore the session | To be completed |
| TC-08 | Open a movie detail page | Movie information and booking link appear | To be completed |
| TC-09 | Try booking without selecting seats | Booking is blocked by client-side validation | To be completed |
| TC-10 | Book one or more seats for a future date | Confirmation page displays booking details and total | To be completed |
| TC-11 | Open My Bookings | Current user's booking is listed | To be completed |
| TC-12 | Open `/health` | JSON health response is returned | To be completed |

**Important:** This checklist is a test plan, not a claim that every test has been executed. Fill in the result/evidence column after running each test.
