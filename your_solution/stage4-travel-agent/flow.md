# תרשים זרימה

```mermaid
flowchart TD
    S["תרחיש (s1–s4)"] --> TA["סוכן הנסיעות (Orchestrator)"]
    TA --> LB["1. Logistics & Budget Agent<br/>(יעד, תחבורה, מלון, תקציב)"]
    LB --> TA
    TA -->|"וטו תקציב (עד 3 סבבים)"| LB
    TA -->|"שלד מאושר"| IT["2. Itinerary Agent<br/>(מסלול יומי ופשרות)"]
    IT --> TA
    TA --> CG["3. Compliance & Guardrails Agent<br/>(דרכונים, מדרגות, שבת, זמנים, Grounding)"]
    CG --> TA
    TA -->|"פסילה / וטו (עד 3 סבבים)"| Repair{"מי אחראי לתיקון?"}
    Repair -->|"לוגיסטיקה/תקציב/דרכון"| LB
    Repair -->|"פעילות/שעות/זמנים"| IT
    TA --> OK{"הכול אושר<br/>במגבלת 3 סבבים?"}
    OK -->|"כן"| P["trip_plan (feasible)<br/>+ trace.json"]
    OK -->|"לא"| ALT["בניית 2 חלופות מלאות<br/>(עם relaxes)"]
    ALT --> H["trip_plan (infeasible)<br/>+ 2 חלופות + question_for_human<br/>+ trace.json"]
```