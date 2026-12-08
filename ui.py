"""Shared widgets for the single-window editor."""
import tkinter as tk
from tkinter import ttk

BG = '#141a21'
NAV = '#10151b'
CARD = '#1c252e'
FIELD = '#111820'
EDGE = '#34414d'
FG = '#edf2f5'
MUTED = '#a4b4c1'
ACCENT = '#79dcc1'
ACTIVE = '#213b36'
ERROR = '#ffb899'
FONT = 'Segoe UI'


def theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    root.configure(background=BG)
    root.option_add('*TCombobox*Listbox.background', FIELD)
    root.option_add('*TCombobox*Listbox.foreground', FG)
    root.option_add('*TCombobox*Listbox.selectBackground', ACTIVE)
    style.configure('.', background=BG, foreground=FG, font=(FONT, 10))
    for name, color in [('TFrame', BG), ('Card.TFrame', CARD)]:
        style.configure(name, background=color)
    for name, bg, fg, font in [
        ('TLabel', BG, FG, (FONT, 10)), ('Muted.TLabel', BG, MUTED, (FONT, 9)),
        ('Title.TLabel', BG, FG, (FONT, 20, 'bold')),
        ('Group.TLabel', BG, FG, (FONT, 12, 'bold')),
        ('Card.TLabel', CARD, FG, (FONT, 10)),
        ('CardTitle.TLabel', CARD, FG, (FONT, 11, 'bold')),
        ('CardMuted.TLabel', CARD, MUTED, (FONT, 9)),
        ('Count.TLabel', BG, ACCENT, (FONT, 10)),
    ]:
        style.configure(name, background=bg, foreground=fg, font=font)
    for name in ('TEntry', 'TCombobox', 'TSpinbox'):
        style.configure(name, fieldbackground=FIELD, background=CARD, foreground=FG,
                        arrowcolor=MUTED, insertcolor=FG, bordercolor=EDGE,
                        darkcolor=FIELD, lightcolor=FIELD, padding=(7, 4))
        style.map(name, fieldbackground=[('readonly', FIELD)], foreground=[('readonly', FG)])
    for name, bg, fg in [('TButton', CARD, FG), ('Accent.TButton', ACCENT, NAV)]:
        style.configure(name, background=bg, foreground=fg, bordercolor=EDGE if bg==CARD else bg,
                        darkcolor=bg, lightcolor=bg, padding=(10, 5), focuscolor=fg,
                        font=(FONT, 10, 'bold') if bg==ACCENT else (FONT, 10))
        style.map(name, background=[('disabled', CARD), ('active', '#a4ead6' if bg==ACCENT else '#2c3b48')],
                  foreground=[('disabled', MUTED)])
    style.configure('TScrollbar', background=EDGE, troughcolor=BG, borderwidth=0,
                    arrowcolor=MUTED, arrowsize=11, bordercolor=BG, lightcolor=EDGE, darkcolor=EDGE,
                    gripcount=0)
    style.configure('TSeparator', background=EDGE)
    style.configure('TCheckbutton', background=BG, foreground=FG, indicatorbackground=FIELD,
                    indicatorforeground=ACCENT, focuscolor=ACCENT)
    style.map('TCheckbutton', background=[('active', BG)])
    style.configure('Horizontal.TProgressbar', background=ACCENT, troughcolor=BG, borderwidth=0)


class Scroller(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0, takefocus=0)
        bar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set, yscrollincrement=16)
        bar.pack(side='right', fill='y')
        self.canvas.pack(fill='both', expand=True)
        self.body = ttk.Frame(self.canvas, padding=(0, 0, 12, 12))
        self.item = self.canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfigure(self.item, width=e.width))
        self.body.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))

    def reveal(self, widget):
        self.update_idletasks()
        if not widget.winfo_ismapped():
            return
        y = widget.winfo_rooty() - self.canvas.winfo_rooty()
        height = self.canvas.winfo_height()
        if y < 0 or y + widget.winfo_height() > height:
            absolute = widget.winfo_rooty() - self.body.winfo_rooty()
            if y > 0:
                absolute -= height - widget.winfo_height() - 6
            self.canvas.yview_moveto(max(0, absolute) / max(1, self.body.winfo_height()))


def panel(parent, title):
    box = ttk.Frame(parent, style='Card.TFrame', padding=(12, 9))
    box.pack(fill='x', pady=(0, 7))
    ttk.Label(box, text=title, style='CardTitle.TLabel').pack(anchor='w', pady=(0, 5))
    return box


def toggle(parent, text, var):
    widget = tk.Checkbutton(parent, text=text, variable=var, font=(FONT, 10), bg=CARD,
                            fg=FG, activebackground=CARD, activeforeground=ACCENT, selectcolor=FIELD,
                            highlightcolor=ACCENT, highlightbackground=CARD, anchor='w',
                            justify='left', borderwidth=0, relief='flat', padx=4, pady=3)
    widget.bind('<Configure>', lambda e: widget.configure(wraplength=max(100, e.width - 35)))
    return widget


def text_box(parent, height, **kw):
    return tk.Text(parent, height=height, width=1, bg=FIELD, fg=FG, insertbackground=FG,
                   selectbackground='#365957', font=(FONT, 10), relief='flat', padx=8, pady=6,
                   highlightthickness=1, highlightbackground=EDGE, highlightcolor=ACCENT, **kw)


def list_box(parent, height, horizontal=False, **kw):
    frame = ttk.Frame(parent)
    frame.pack(fill='x', pady=5)
    box = tk.Listbox(frame, height=height, width=1, bg=FIELD, fg=FG, font=(FONT, 10),
                     bd=0, highlightthickness=1, highlightbackground=EDGE, highlightcolor=ACCENT,
                     selectforeground=FG, selectbackground='#32574f', exportselection=False, **kw)
    bar = ttk.Scrollbar(frame, orient='vertical', command=box.yview)
    box.configure(yscrollcommand=bar.set)
    if horizontal:
        hbar = ttk.Scrollbar(frame, orient='horizontal', command=box.xview)
        box.configure(xscrollcommand=hbar.set)
        hbar.pack(side='bottom', fill='x')
    bar.pack(side='right', fill='y')
    box.pack(fill='x', expand=True)
    return box
