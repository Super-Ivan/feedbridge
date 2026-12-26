import ctypes
import msvcrt
import os
import ssl
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, filedialog, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText
from concurrent.futures import ThreadPoolExecutor
from sender import Sender, Radio, preview, Notice, DEST

INK="#122e35"
TEAL="#115e59"
PAPER="#f5f5ed"

class Window:
    def __init__(self,root,sender):
        self.root,self.sender=root,sender
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.busy=False
        self.draft=None
        root.title("单篇投递  ·  黑曜石电台")
        root.configure(bg=PAPER)
        root.geometry(f"{min(840,root.winfo_screenwidth()-50)}x{min(770,root.winfo_screenheight()-105)}")
        root.minsize(560,530)
        root.protocol("WM_DELETE_WINDOW",self.close)
        tkfont.nametofont("TkDefaultFont").configure(family="Microsoft YaHei UI",size=10)
        top=tk.Frame(root,bg=INK,padx=22,pady=14)
        top.pack(fill="x")
        tk.Label(top,text="单篇投递",bg=INK,fg="white",font=("Microsoft YaHei UI",18,"bold")).pack(anchor="w")
        tk.Label(top,text="仅投至电台收件箱    "+DEST+"    ·    不公开，不制播",bg=INK,fg="#b2dfd8").pack(anchor="w")
        self.status=tk.StringVar(value="尚未读取文件。确认投递前，所有预览操作都在本机完成。")
        tk.Label(root,textvariable=self.status,bg="#e3eee8",fg=INK,justify="left",anchor="w",padx=20,pady=10,wraplength=520).pack(side="bottom",fill="x")
        self.tabs=ttk.Notebook(root)
        self.tabs.pack(fill="both",expand=True,padx=18,pady=12)
        view=tk.Frame(self.tabs,bg=PAPER,padx=12,pady=12)
        history=tk.Frame(self.tabs,bg=PAPER,padx=12,pady=12)
        self.tabs.add(view,text="   选择与预览   ")
        self.tabs.add(history,text="   记录与撤回   ")
        def button(frame,text,fn):
            return tk.Button(frame,text=text,command=fn,bg=TEAL,fg="white",activebackground=INK,
                activeforeground="white",disabledforeground="#adcbc4",font=("Microsoft YaHei UI",10,"bold"),
                padx=14,pady=7,bd=0,cursor="hand2")
        def label(frame,text):
            return tk.Label(frame,text=text,bg=PAPER,fg=INK,anchor="w",justify="left",wraplength=510)
        row=tk.Frame(view,bg=PAPER)
        row.pack(fill="x")
        self.choose=button(row,"选择一篇笔记…",self.pick)
        self.choose.pack(side="left")
        label(row,"    UTF-8  ·  Markdown / TXT  ·  最大 500 KiB").pack(side="left")
        self.head=label(view,"未选择文件")
        self.head.pack(anchor="w",pady=9)
        actions=tk.Frame(view,bg=PAPER)
        actions.pack(side="bottom",fill="x",pady=5)
        self.checked=tk.BooleanVar()
        self.check=tk.Checkbutton(actions,text="已核对全文，同意发送本次预览",variable=self.checked,command=self.enable,
            bg=PAPER,fg=INK,activebackground=PAPER,wraplength=270,anchor="w",justify="left")
        self.check.pack(side="left")
        self.send=button(actions,"确认投递",self.submit)
        self.send.pack(side="right")
        label(view,"自动脱敏可能遗漏姓名或业务信息。请核对全文。第一行也会作为标题发送。如需修改，请编辑原文再重新选择。").pack(side="bottom",anchor="w",pady=8)
        self.text=ScrolledText(view,bg="#fffefa",fg=INK,wrap="word",font=("Microsoft YaHei UI",11),
            padx=14,pady=12,relief="flat",state="disabled",height=6,width=30,spacing3=5)
        self.text.pack(expand=True,fill="both")
        label(history,"本机记录 · 选中一条后可撤回，不需要原文件。撤回只移出收件箱，不能收回已被阅读或保存的副本。").pack(fill="x",pady=6)
        self.undo=button(history,"撤回所选笔记",self.withdraw)
        self.undo.pack(side="bottom",anchor="e",pady=8)
        self.tree=ttk.Treeview(history,columns=("title","rev","status"),show="headings",selectmode="browse")
        for col,title,width in (("title","笔记标题",310),("rev","版本",60),("status","状态",95)):
            self.tree.heading(col,text=title)
            self.tree.column(col,width=width,minwidth=48,stretch=col=="title")
        scrollbar=ttk.Scrollbar(history,command=self.tree.yview)
        scrollbar.pack(side="right",fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",lambda _:self.enable())
        self.refresh()
    def close(self):
        if self.busy:
            self.status.set("请等待本次请求完成，避免遗漏回执。")
            return
        self.pool.shutdown(wait=False)
        self.root.destroy()
    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for key,r in reversed(list(self.sender.state["items"].items())):
            self.tree.insert("","end",iid=key,values=(r["title"],r["event"]["revision"],r["status"]))
        self.enable()
    def enable(self):
        self.choose.config(state="disabled" if self.busy else "normal")
        self.check.config(state="normal" if self.draft and not self.busy else "disabled")
        self.send.config(state="normal" if self.draft and self.checked.get() and not self.busy else "disabled")
        keys=self.tree.selection()
        active=keys and self.sender.state["items"].get(keys[0],{}).get("status") not in (None,"已撤回")
        self.undo.config(state="normal" if active and not self.busy else "disabled")
    def clear(self):
        self.checked.set(False)
        self.draft=None
        self.text.config(state="normal")
        self.text.delete("1.0","end")
        self.text.config(state="disabled")
        self.head.config(text="未选择文件")
        self.enable()
    def pick(self):
        self.clear()
        filename=filedialog.askopenfilename(title="仅选择一篇笔记",filetypes=[("支持的笔记","*.md *.markdown *.txt")])
        if not filename:
            self.status.set("已取消，未发送。")
            return
        try:
            doc=preview(filename)
            key=self.sender.identity(filename)
            old=self.sender.state["items"].get(key)
            self.head.config(text=("更新已有笔记" if old else "新笔记")+"  ·  "+str(len(doc["body"]))+" 字符  ·  "+doc["title"][:32])
            self.text.config(state="normal")
            self.text.insert("1.0",doc["body"])
            self.text.config(state="disabled")
            self.draft=(key,doc,filename)
            self.status.set("相同内容已送达，无需重复投递。" if self.sender.already_sent(key,doc)
                            else "本地脱敏预览 · 发送前会复查，内容变化需重新选择。")
        except Notice as e:
            self.status.set(str(e))
        except Exception:
            self.status.set("无法读取此文件，请选择本机可读的普通 UTF-8 笔记。")
        self.enable()
    def submit(self):
        if self.busy or not self.checked.get() or not self.draft:return
        key,doc,filename=self.draft
        if not messagebox.askyesno("确认发送这篇预览？","接收方  "+DEST+"\n\n仅入箱，不加入公开 RSS，不授权编辑或语音。",default="no"):
            self.checked.set(False)
            self.status.set("已取消，未发送。")
            self.enable()
            return
        secret=None
        if not self.sender.state.get("source"):
            secret=simpledialog.askstring("首次配对","请输入新版电台登录密码，仅用于本次配对，不保存。",show="*",parent=self.root)
            if not secret:
                self.status.set("已取消配对，未发送。")
                return
        self.run(key,doc,secret,filename)
    def withdraw(self):
        if self.busy or not self.tree.selection():return
        key=self.tree.selection()[0]
        if messagebox.askyesno("撤回确认","将从电台收件箱移除这篇笔记，原文件不变。已保存的副本无法收回。",default="no"):
            self.clear()
            self.run(key,None,None)
    def run(self,key,doc,secret,filename=None):
        self.busy=True
        self.status.set("正在等待电台确认…")
        self.enable()
        def action():
            if doc is not None:
                return self.sender.send_preview(filename,key,doc,secret,confirmed=True)
            return self.sender.deliver(key,doc,confirmed=True)
        future=self.pool.submit(action)
        def done():
            if not future.done():
                self.root.after(120,done)
                return
            self.busy=False
            try:
                result=future.result()
                self.status.set(result+"。可在「记录与撤回」查看。")
                self.clear()
            except Notice as e:
                self.clear()
                self.status.set(str(e))
            except ssl.SSLError:
                self.status.set("证书验证失败，已停止。请联系管理员核对证书。")
            except Exception:
                self.status.set("未取得确认，请检查内网和时钟。先核对收件箱，再重试同一操作或撤回。")
            self.refresh()
        done()

def main():
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    root.withdraw()
    folder=Path(os.environ["LOCALAPPDATA"])/"RadioSingle"/"P4"
    try:
        folder.mkdir(parents=True,exist_ok=True)
        lock=(folder/"session.lock").open("a+b")
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        sender=Sender(folder,Radio())
        Window(root,sender)
    except Exception:
        messagebox.showerror("无法启动单篇投递","请检查是否已打开工具、本机记录是否可读，或联系管理员。不要删除历史记录。",parent=root)
        root.destroy()
        return
    root.deiconify()
    root.mainloop()

if __name__=="__main__":
    main()
