# youdao_export_fixer

## 目的

本项目用来解决两个问题：

1. 有道云笔记官方客户端导出的 Markdown 文件中图片没有下载到本地
2. 有道云笔记官方客户端导出非 Markdown 笔记为 `.note.pdf`

两个脚本：

- `fix_youdao_export_images.py`: 下载 Markdown 中的在线图片到本地并自动替换图片路径为本地路径
- `convert_note_pdf_to_md.py`: 把 `.note.pdf` 转为 Markdown 文件，且自动提取出 PDF 中图片

## 使用 `fix_youdao_export_images.py`

### 1. 安装依赖：

```cmd
pip install -r requirements.txt
```

### 2. 配置 `cookie.txt`

1. 注意：以下操作基于Edge，其它浏览器流程类似
2. 登录网页版有道云笔记：`https://note.youdao.com/signIn/group.html`
3. 登录成功后按 `F12` 打开开发者工具
4. 点击"网络" --> 刷新网页 --> 点击"🔍" --> 输入"YNOTE_CSTK" --> 点击"Cookie"
5. 将整段 Cookie 复制粘贴到脚本同级目录的 `cookie.txt` 文件中
![image](images/exampl.png)

### 3. 运行脚本

`-i` ：传有道云官方客户端导出的笔记在本地的绝对路径(只接受目录路径)

```cmd
python fix_youdao_export_images.py -i "Youdao_Note_Path"
```

### 4. 功能|边界

**功能**

1. 扫描输入目录下所有 `.md`
2. 在 `.md` 同级目录创建或复用 `images/`
3. 将在线图片下载到 `images/`
4. 将 Markdown 中的远程链接替换为图片的本地相对路径

**边界**

- 只处理 `.md` 文件
- 只处理 `https://note.youdao.com/xxx` 的 Markdown 图片链接
- 多个 `.md` 在同一目录下时，共用一个 `images/`
- 已存在的图片会直接复用

## 使用 `convert_note_pdf_to_md.py`

### 1. 安装依赖：

如果之前已经运行过命令可以略过

```cmd
pip install -r requirements.txt
```

### 2. 运行脚本

```cmd
python convert_note_pdf_to_md.py -i "Youdao_Note_Path"
```

### 3. 功能|边界|注意

**功能**

1. 扫描输入目录下所有 `.note.pdf`
2. 调用 pymupdf4llm 库
    - 把每个 PDF 转成同名 `.md` 文件
    - 将 PDF 中图片提取到该 `.md` 同级的 `images/`

**边界**

- 只处理 `.note.pdf` 文件
- 原 PDF 文件保留

**注意**

- 脚本报错找不到文件时一般都是被转换的 `.note.pdf` 文件路径有特殊字符，修改路径或文件名后重试即可

## 参考

- 参考项目：`https://github.com/DeppWang/youdaonote-pull`
- 依赖项目：`https://github.com/pymupdf/pymupdf4llm`
