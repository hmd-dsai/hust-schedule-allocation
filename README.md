# Schedule allocation - HUST

## script/

- `main.py`: main allocator, use OR-tools; return top feasible solutions
- `penalties.py`: re-sort feasible solutions by penalties
- `prep.py`: data preprocessing

## input/

- `input/course`: list of courses taken, along with characteristics (require TN; separate LT, BT; keywords to look for in `Ghi chú` column; ...)
- `input/data`: full timetable 

## Tree

```
.
├── .gitignore
├── README.md
├── config.json
├── input
│   ├── course
│   │   └── .json.example
│   └── data
│       └── hust-timetable-20261-frc-2026_07_19.csv
├── output
├── requirements.txt
└── script
    ├── main.py
    ├── penalties.py
    └── prep.py
```