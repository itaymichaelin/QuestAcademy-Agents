# דיאגרמת הצוות

כל התקשורת בצוות עוברת דרך **סוכן הנסיעות הראשי (Travel Agent / Orchestrator)** בלבד (Hub-and-Spoke), וכל הודעה, פסילה ותיקון מתועדים ב-`trace`.

```mermaid
flowchart TD
    User["נועה / קלט תרחיש<br/>(s1–s4 JSON)"] --> TA

    TA["<b>Travel Agent (Orchestrator)</b><br/>מנהל סדר עבודה, סבבי תיקון (עד 3),<br/>עצירה, חלופות ו-trace"]

    TA -- "1. בקשה לשלד + תקציב<br/>(או תיקון לאחר וטו)" --> LB
    LB["<b>Logistics & Budget Agent</b><br/>יעד, תחבורה, מלון, תקציב קבוצתי ואישי<br/><i>(וטו על חריגת תקציב)</i>"]
    LB -- "שלד לוגיסטי + חישוב תקציב / וטו תקציב" --> TA

    TA -- "2. בקשה למסלול יומי<br/>(בתוך חלונות זמן ותקציב פנוי)" --> IT
    IT["<b>Itinerary Agent</b><br/>פעילויות, ארוחות והעדפות קבוצה<br/><i>(ללא זכות וטו)</i>"]
    IT -- "הצעת מסלול יומי (days + tradeoffs)" --> TA

    TA -- "3. הצעה מלאה לבדיקת חוקים" --> CG
    CG["<b>Compliance & Guardrails Agent</b><br/>דרכונים, מדרגות, שעות פתיחה, שבת,<br/>זמני תחבורה ו-Grounding<br/><i>(וטו על כל אילוץ קשיח)</i>"]
    CG -- "אישור (PASS) או וטו מפורט (VETO)" --> TA

    TA -- "אושר על ידי כולם" --> OutFeasible["פלט: trip_plan (feasible)<br/>+ trace.json"]
    TA -- "נכשל לאחר 3 סבבים / סתירה" --> OutInfeasible["פלט: trip_plan (infeasible)<br/>+ 2 חלופות מלאות + question_for_human<br/>+ trace.json"]