# Quest 2 – Multi-Agent Travel Planner

מערכת צוות סוכני AI לתכנון טיול קבוצתי (5 מטיילים) תחת אילוצי תקציב, נגישות, תזונה ודרכונים, עם מנגנון וטו, תיקון (עד 3 סבבים) ופנייה לאדם במצב infeasible.
נבנה ב-Python באמצעות Google GenAI SDK (gemini-3.5-flash-lite / gemini-3.1-flash-lite), עם 3 סוכנים מתמחים (logistics-budget, itinerary, compliance) וסוכן נסיעות ראשי (	ravel-agent).

## איך מריצים
1. יוצרים סביבה וירטואלית ומתקינים תלויות (pip install google-genai python-dotenv).
2. מעתיקים את your_solution/yourProjectCode/env.example לקובץ .env ומכניסים GEMINI_API_KEY.
3. מריצים: python your_solution/yourProjectCode/stage4_orchestrator.py ולאחר מכן python instructions_and_data/selfValidationTool/validate.py.
