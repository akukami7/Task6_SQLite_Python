
# Task6_SQLite_GUI — Контакты на SQLite (Tkinter GUI)
# Python 3.7+; без сторонних библиотек.

import sqlite3
import csv
import json
import shutil
from pathlib import Path
from typing import Optional, List, Dict, Any
import datetime as dt
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
EXPORTS_DIR = APP_DIR / "exports"
BACKUPS_DIR = APP_DIR / "backups"
DB_PATH = DATA_DIR / "app.db"

def ensure_dirs() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    EXPORTS_DIR.mkdir(exist_ok=True)
    BACKUPS_DIR.mkdir(exist_ok=True)

def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA foreign_keys=ON;")
    con.execute("PRAGMA synchronous=NORMAL;")
    return con

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT UNIQUE,
    email TEXT,
    note  TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);
CREATE INDEX IF NOT EXISTS idx_contacts_phone ON contacts(phone);
CREATE TRIGGER IF NOT EXISTS trg_contacts_updated
AFTER UPDATE ON contacts
FOR EACH ROW
BEGIN
    UPDATE contacts SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = NEW.id;
END;
"""

def init_db() -> None:
    ensure_dirs()
    with connect() as con:
        con.executescript(SCHEMA)

def normalize_phone(phone: str) -> str:
    phone = (phone or "").strip()
    if not phone:
        return ""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if phone.lstrip().startswith("+"):
        return "+" + digits
    return digits

def now_stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")

# ---- CRUD helpers ----
def create_contact(name: str, phone: str, email: str, note: str) -> None:
    if not name.strip():
        raise ValueError("Имя не может быть пустым.")
    phone_norm = normalize_phone(phone)
    with connect() as con:
        try:
            con.execute(
                "INSERT INTO contacts(name, phone, email, note) VALUES (?,?,?,?)",
                (name.strip(), phone_norm or None, (email or "").strip() or None, (note or "").strip() or None)
            )
        except sqlite3.IntegrityError as e:
            if "UNIQUE constraint failed: contacts.phone" in str(e):
                raise ValueError("Такой телефон уже существует.") from e
            raise

def update_contact(cid: int, name: str, phone: str, email: str, note: str) -> None:
    if not name.strip():
        raise ValueError("Имя не может быть пустым.")
    with connect() as con:
        try:
            con.execute(
                "UPDATE contacts SET name=?, phone=?, email=?, note=? WHERE id=?",
                (name.strip(), normalize_phone(phone) or None, (email or "").strip() or None, (note or "").strip() or None, cid)
            )
        except sqlite3.IntegrityError as e:
            if "UNIQUE constraint failed: contacts.phone" in str(e):
                raise ValueError("Телефон уже используется другим контактом.") from e
            raise

def delete_contact(cid: int) -> None:
    with connect() as con:
        con.execute("DELETE FROM contacts WHERE id=?", (cid,))

def search_contacts(q: str, limit: int=500, offset: int=0, order: str="name") -> List[Dict[str, Any]]:
    q = f"%{(q or '').strip()}%"
    order_sql = "name COLLATE NOCASE ASC" if order == "name" else "created_at DESC"
    with connect() as con:
        cur = con.execute(f"""
            SELECT id, name, COALESCE(phone,'') AS phone, COALESCE(email,'') AS email, COALESCE(note,'') AS note,
                   created_at, updated_at
            FROM contacts
            WHERE name LIKE ? OR phone LIKE ? OR email LIKE ? OR note LIKE ?
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
        """, (q, q, q, q, limit, offset))
        return [dict(r) for r in cur.fetchall()]

def count_contacts() -> int:
    with connect() as con:
        cur = con.execute("SELECT COUNT(*) FROM contacts")
        (n,) = cur.fetchone()
        return int(n)

def export_csv(path: Optional[Path] = None) -> Path:
    rows = search_contacts("", limit=10**9)
    if not path:
        path = EXPORTS_DIR / f"contacts_{now_stamp()}.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id","name","phone","email","note","created_at","updated_at"])
        w.writeheader()
        w.writerows(rows)
    return path

def export_json(path: Optional[Path] = None) -> Path:
    rows = search_contacts("", limit=10**9)
    if not path:
        path = EXPORTS_DIR / f"contacts_{now_stamp()}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    return path

def import_csv(path: Path) -> dict:
    added, skipped = 0, 0
    with open(path, "r", encoding="utf-8") as f, connect() as con:
        r = csv.DictReader(f)
        for row in r:
            name = (row.get("name") or "").strip()
            phone = normalize_phone(row.get("phone") or "")
            email = (row.get("email") or "").strip() or None
            note  = (row.get("note") or "").strip() or None
            if not name:
                skipped += 1
                continue
            try:
                con.execute("INSERT INTO contacts(name, phone, email, note) VALUES (?,?,?,?)",
                            (name, phone or None, email, note))
                added += 1
            except sqlite3.IntegrityError:
                skipped += 1
    return {"added": added, "skipped": skipped}

def backup_db() -> Path:
    dest = BACKUPS_DIR / f"app_{now_stamp()}.db"
    with connect() as con:
        con.execute("VACUUM")
    shutil.copy2(DB_PATH, dest)
    return dest

# ---- GUI ----
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Контакты — SQLite")
        self.geometry("900x600")
        self.minsize(820, 520)

        self._make_menu()

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)

        self.page_add = ttk.Frame(nb)
        self.page_list = ttk.Frame(nb)
        self.page_tools = ttk.Frame(nb)

        nb.add(self.page_add, text="Добавить")
        nb.add(self.page_list, text="Поиск / Список")
        nb.add(self.page_tools, text="Импорт / Экспорт")

        self._build_add()
        self._build_list()
        self._build_tools()

        self.refresh_table()

    def _make_menu(self):
        menubar = tk.Menu(self)
        self.config(menu=menubar)

        m_file = tk.Menu(menubar, tearoff=False)
        m_file.add_command(label="Резервная копия БД", command=self._backup)
        m_file.add_separator()
        m_file.add_command(label="Выход", command=self.destroy)
        menubar.add_cascade(label="Файл", menu=m_file)

        m_help = tk.Menu(menubar, tearoff=False)
        m_help.add_command(label="О программе", command=lambda: messagebox.showinfo("О программе",
            "Task6_SQLite_GUI — простой менеджер контактов (SQLite + Tkinter)"))
        menubar.add_cascade(label="Справка", menu=m_help)

    # --- Страница Добавить ---
    def _build_add(self):
        frm = self.page_add
        pad = {'padx': 8, 'pady': 6}

        ttk.Label(frm, text="Имя*").grid(row=0, column=0, sticky="w", **pad)
        self.e_name = ttk.Entry(frm, width=40)
        self.e_name.grid(row=0, column=1, sticky="we", **pad)

        ttk.Label(frm, text="Телефон").grid(row=1, column=0, sticky="w", **pad)
        self.e_phone = ttk.Entry(frm, width=40)
        self.e_phone.grid(row=1, column=1, sticky="we", **pad)

        ttk.Label(frm, text="Email").grid(row=2, column=0, sticky="w", **pad)
        self.e_email = ttk.Entry(frm, width=40)
        self.e_email.grid(row=2, column=1, sticky="we", **pad)

        ttk.Label(frm, text="Заметка").grid(row=3, column=0, sticky="w", **pad)
        self.e_note = ttk.Entry(frm, width=40)
        self.e_note.grid(row=3, column=1, sticky="we", **pad)

        btn = ttk.Button(frm, text="Добавить", command=self._on_add)
        btn.grid(row=4, column=1, sticky="e", **pad)

        frm.columnconfigure(1, weight=1)

    def _on_add(self):
        name = self.e_name.get().strip()
        phone = self.e_phone.get().strip()
        email = self.e_email.get().strip()
        note  = self.e_note.get().strip()
        try:
            create_contact(name, phone, email, note)
            messagebox.showinfo("Готово", "Контакт добавлен.")
            self.e_name.delete(0, tk.END)
            self.e_phone.delete(0, tk.END)
            self.e_email.delete(0, tk.END)
            self.e_note.delete(0, tk.END)
            self.refresh_table()
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))

    # --- Страница Список/Поиск ---
    def _build_list(self):
        frm = self.page_list
        top = ttk.Frame(frm)
        top.pack(fill="x", padx=8, pady=6)

        ttk.Label(top, text="Поиск:").pack(side="left")
        self.q_var = tk.StringVar()
        e = ttk.Entry(top, textvariable=self.q_var, width=40)
        e.pack(side="left", padx=6)
        ttk.Button(top, text="Найти", command=self.refresh_table).pack(side="left", padx=4)
        ttk.Button(top, text="Сброс", command=self._reset_search).pack(side="left", padx=4)

        columns = ("id","name","phone","email","note","created_at","updated_at")
        self.tree = ttk.Treeview(frm, columns=columns, show="headings", selectmode="browse")
        for c in columns:
            self.tree.heading(c, text=c)
        self.tree.column("id", width=50, anchor="center")
        self.tree.column("name", width=160)
        self.tree.column("phone", width=120)
        self.tree.column("email", width=180)
        self.tree.column("note", width=200)
        self.tree.column("created_at", width=160)
        self.tree.column("updated_at", width=160)
        vsb = ttk.Scrollbar(frm, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8,0), pady=(0,8))
        vsb.pack(side="left", fill="y", padx=(0,8), pady=(0,8))

        bottom = ttk.Frame(frm)
        bottom.pack(fill="x", padx=8, pady=6)
        ttk.Button(bottom, text="Редактировать", command=self._edit_selected).pack(side="left")
        ttk.Button(bottom, text="Удалить", command=self._delete_selected).pack(side="left", padx=6)
        ttk.Button(bottom, text="Обновить список", command=self.refresh_table).pack(side="right")

    def _reset_search(self):
        self.q_var.set("")
        self.refresh_table()

    def refresh_table(self):
        q = self.q_var.get()
        rows = search_contacts(q, limit=1000, order="name")
        for i in self.tree.get_children():
            self.tree.delete(i)
        for r in rows:
            self.tree.insert("", tk.END, values=(r["id"], r["name"], r["phone"], r["email"], r["note"], r["created_at"], r["updated_at"]))

    def _get_selected_id(self) -> Optional[int]:
        sel = self.tree.selection()
        if not sel:
            return None
        vals = self.tree.item(sel[0], "values")
        try:
            return int(vals[0])
        except Exception:
            return None

    def _edit_selected(self):
        cid = self._get_selected_id()
        if not cid:
            messagebox.showinfo("Выбор", "Выберите контакт в таблице.")
            return
        EditDialog(self, cid, on_saved=self.refresh_table)

    def _delete_selected(self):
        cid = self._get_selected_id()
        if not cid:
            messagebox.showinfo("Выбор", "Выберите контакт в таблице.")
            return
        if messagebox.askyesno("Удалить", f"Точно удалить контакт #{cid}?"):
            delete_contact(cid)
            self.refresh_table()

    # --- Страница Импорт/Экспорт ---
    def _build_tools(self):
        frm = self.page_tools
        pad = {'padx': 8, 'pady': 6}

        ttk.Label(frm, text="Импорт / Экспорт / Бэкап").grid(row=0, column=0, sticky="w", **pad)

        ttk.Button(frm, text="Импорт CSV...", command=self._import_csv).grid(row=1, column=0, sticky="w", **pad)
        ttk.Button(frm, text="Экспорт CSV", command=self._export_csv).grid(row=1, column=1, sticky="w", **pad)
        ttk.Button(frm, text="Экспорт JSON", command=self._export_json).grid(row=1, column=2, sticky="w", **pad)
        ttk.Button(frm, text="Резервная копия БД", command=self._backup).grid(row=1, column=3, sticky="w", **pad)

        frm.columnconfigure(4, weight=1)

    def _import_csv(self):
        path = filedialog.askopenfilename(title="Выбери CSV", filetypes=[("CSV files","*.csv")])
        if not path:
            return
        try:
            res = import_csv(Path(path))
            messagebox.showinfo("Импорт завершён", f"Добавлено: {res['added']}\nПропущено: {res['skipped']}")
            self.refresh_table()
        except Exception as e:
            messagebox.showerror("Ошибка импорта", str(e))

    def _export_csv(self):
        path = filedialog.asksaveasfilename(title="Сохранить CSV", defaultextension=".csv", filetypes=[("CSV","*.csv")])
        if not path:
            return
        try:
            out = export_csv(Path(path))
            messagebox.showinfo("Экспорт CSV", f"Сохранено: {out}")
        except Exception as e:
            messagebox.showerror("Ошибка экспорта", str(e))

    def _export_json(self):
        path = filedialog.asksaveasfilename(title="Сохранить JSON", defaultextension=".json", filetypes=[("JSON","*.json")])
        if not path:
            return
        try:
            out = export_json(Path(path))
            messagebox.showinfo("Экспорт JSON", f"Сохранено: {out}")
        except Exception as e:
            messagebox.showerror("Ошибка экспорта", str(e))

    def _backup(self):
        try:
            out = backup_db()
            messagebox.showinfo("Бэкап", f"Резервная копия: {out}")
        except Exception as e:
            messagebox.showerror("Ошибка бэкапа", str(e))

class EditDialog(tk.Toplevel):
    def __init__(self, parent: App, cid: int, on_saved=None):
        super().__init__(parent)
        self.title(f"Редактировать контакт #{cid}")
        self.resizable(False, False)
        self.cid = cid
        self.on_saved = on_saved
        self.transient(parent)
        self.grab_set()

        # Загрузим текущие данные
        with connect() as con:
            row = con.execute("SELECT * FROM contacts WHERE id=?", (cid,)).fetchone()
        if not row:
            messagebox.showerror("Ошибка", "Контакт не найден.")
            self.destroy()
            return

        pad = {'padx': 8, 'pady': 6}
        ttk.Label(self, text="Имя*").grid(row=0, column=0, sticky="w", **pad)
        self.e_name = ttk.Entry(self, width=40)
        self.e_name.grid(row=0, column=1, sticky="we", **pad)
        self.e_name.insert(0, row["name"])

        ttk.Label(self, text="Телефон").grid(row=1, column=0, sticky="w", **pad)
        self.e_phone = ttk.Entry(self, width=40)
        self.e_phone.grid(row=1, column=1, sticky="we", **pad)
        self.e_phone.insert(0, row["phone"] or "")

        ttk.Label(self, text="Email").grid(row=2, column=0, sticky="w", **pad)
        self.e_email = ttk.Entry(self, width=40)
        self.e_email.grid(row=2, column=1, sticky="we", **pad)
        self.e_email.insert(0, row["email"] or "")

        ttk.Label(self, text="Заметка").grid(row=3, column=0, sticky="w", **pad)
        self.e_note = ttk.Entry(self, width=40)
        self.e_note.grid(row=3, column=1, sticky="we", **pad)
        self.e_note.insert(0, row["note"] or "")

        btns = ttk.Frame(self)
        btns.grid(row=4, column=0, columnspan=2, sticky="e", **pad)
        ttk.Button(btns, text="Сохранить", command=self._save).pack(side="right", padx=6)
        ttk.Button(btns, text="Отмена", command=self.destroy).pack(side="right")

        self.columnconfigure(1, weight=1)

    def _save(self):
        name = self.e_name.get().strip()
        phone = self.e_phone.get().strip()
        email = self.e_email.get().strip()
        note  = self.e_note.get().strip()
        try:
            update_contact(self.cid, name, phone, email, note)
            if self.on_saved:
                self.on_saved()
            self.destroy()
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))

def main():
    init_db()
    app = App()
    app.mainloop()

if __name__ == "__main__":
    main()
