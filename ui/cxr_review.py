"""Cadence AI for CXR and FFDM. Results live with the images, outside the exported scene."""
from PyQt6 import QtCore as C, QtGui as G, QtWidgets as W
from PyQt6.QtCore import Qt
from cadence_ai.eligibility import issue, validate
from ui import mammo_review
from pathlib import Path
import json

KEY = "ai/accepted_cxr11_mammo1_notice_41"
NOTICE = ("ИИ НЕ заменяет работу врача и его заключение.\n\n"
          "Cadence — неофициальная программа для просмотра снимков. У неё нет лицензии "
          "на медицинскую диагностику. ИИ может пропустить патологию или дать ложную тревогу. "
          "Не принимайте решения о лечении по его подсказкам.\n\n"
          "В пределах, допускаемых законом, автор не несёт ответственности за ошибки ИИ "
          "и последствия использования его результатов.")
SCOPE = (
    "<h3>Что умеет ИИ</h3>"
    "<p>Анализирует прямые рентгенограммы органов грудной клетки в DICOM "
    "(CR или DX, проекции PA и AP). Показывает маски и контуры лёгких и сердца, "
    "приближение КТИ, оценки вероятностей обученных признаков и доступные зоны внимания.</p>"
    "<h3>Маммография · WBF</h3>"
    "<p>Цифровые маммограммы MG для просмотра. Откройте CC и MLO одной стороны "
    "из одного исследования. ИИ оценит категории BI-RADS 1–5, плотность A–D "
    "и выделит зоны внимания для каждой проекции отдельно.</p>"
    "<p>Исследовательская модель проверена на 92 из 1000 исследований теста VinDr-Mammo. "
    "Особенно ограничено выявление кальцинатов и асимметрии. Не предназначена для "
    "самостоятельной диагностики. Не используйте для плёнок, томосинтеза или контрастных снимков.</p>"
    "<h3>Что недоступно</h3>"
    "<p>КТ, МРТ, УЗИ, боковые проекции ОГК (LATERAL), другие области тела "
    "и многокадровые исследования.</p>"
    "<h3>Ограничения</h3>"
    "<p>ИИ не ставит диагнозы и не оценивает туберкулёз. Слабо распознаёт мелкие очаги, "
    "переломы и пневмоторакс. Отсутствие рамки или сигнала не исключает патологию.</p>"
    "<p>Проверяются теги DICOM. Ошибочная маркировка может остаться незамеченной. "
    "Высокая чувствительность увеличивает число ложных тревог. Требуется проверка врачом.</p>"
)

def information(host, confirm=False):
    dialog = W.QDialog(host)
    dialog.setWindowTitle("Cadence AI  ·  Перед началом работы" if confirm else "О возможностях ИИ")
    dialog.setObjectName("cxrNotice")
    dialog.resize(min(570, host.screen().availableGeometry().width()-30),
                  min(660, host.screen().availableGeometry().height()-60))
    layout = W.QVBoxLayout(dialog)
    layout.setContentsMargins(20,18,20,16)
    layout.setSpacing(12)
    text = W.QLabel(NOTICE)
    text.setWordWrap(True)
    font = text.font()
    font.setBold(True)
    text.setFont(font)
    layout.addWidget(text)
    info = W.QTextBrowser()
    info.setHtml(SCOPE)
    layout.addWidget(info,1)
    buttons = W.QDialogButtonBox()
    if confirm:
        check = W.QCheckBox("Я понимаю ограничения ИИ")
        check.setObjectName("acknowledge")
        layout.addWidget(check)
        accept = buttons.addButton("Включить ИИ", W.QDialogButtonBox.ButtonRole.AcceptRole)
        accept.setObjectName("enableAI")
        accept.setEnabled(False)
        accept.setAutoDefault(False)
        check.toggled.connect(accept.setEnabled)
        buttons.addButton("Отмена", W.QDialogButtonBox.ButtonRole.RejectRole).setDefault(True)
    else:
        buttons.addButton("Закрыть", W.QDialogButtonBox.ButtonRole.RejectRole)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    result = dialog.exec() == W.QDialog.DialogCode.Accepted and confirm and check.isChecked()
    dialog.deleteLater()
    return result

def request_consent(host):
    settings = host.settings
    if settings is not None and settings.value(KEY,False,type=bool):
        return True
    if not information(host,True):
        return False
    if settings is not None:
        settings.setValue(KEY,True)
        settings.sync()
    return True

def unavailable(data):
    if data.original_array is None:
        return "Откройте снимок ОГК или пару маммограмм в DICOM."
    if data.file_type != "dicom":
        return "Требуется исходный файл DICOM с данными о проекции и области тела."
    return issue(data.modality,data.body_part,data.view_position,data.number_of_frames)

class Signals(C.QObject):
    done = C.pyqtSignal(object,object,str)

class Session:
    engine = None
    mammo = None

    def analyze(self, ds, preset):
        if self.engine is None:
            from cadence_ai import Engine
            self.engine = Engine()
        return self.engine.analyze(ds,preset)

    def analyze_pair(self, datasets, preset):
        if self.mammo is None:
            from cadence_ai.mammo.engine import Engine
            self.mammo = Engine()
        return self.mammo.analyze(datasets, preset)

class Job(C.QRunnable):
    def __init__(self,members,session,preset):
        super().__init__()
        self.signals = Signals()
        self.session = session
        self.inputs = [(d, d.original_array, d.file_path, d.mammo_frame) for d in members]
        self.preset = preset

    def run(self):
        try:
            import numpy as np
            import pydicom
            datasets = []
            for d, pixels, path, frame in self.inputs:
                ds = pydicom.dcmread(path)
                if frame:
                    from cadence_ai.mammo.eligibility import describe
                    changed = describe(ds) != frame
                else:
                    validate(ds)
                    changed = str(ds.ViewPosition).strip().upper() != d.view_position.strip().upper()
                if (changed or str(ds.Modality) != d.modality
                        or str(ds.PhotometricInterpretation) != d.photometric_interpretation
                        or not np.array_equal(ds.pixel_array, pixels)):
                    raise ValueError("Файл изменился. Откройте снимок заново.")
                datasets.append(ds)
            report = (self.session.analyze_pair(datasets,self.preset) if len(datasets)==2
                      else self.session.analyze(datasets[0],self.preset))
            self.signals.done.emit(self,report,"")
        except (FileNotFoundError, ImportError):
            self.signals.done.emit(self,None,"Не найден снимок, модель или компонент локального ИИ.")
        except ValueError as exc:
            self.signals.done.emit(self,None,str(exc)[:180])
        except Exception as exc:
            self.signals.done.emit(self,None,"Не удалось обработать файл. "+type(exc).__name__)

def label(text):
    item = W.QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    return item

class Review(W.QDockWidget):
    def __init__(self,host):
        super().__init__("ИИ-анализ   ·   ОГК   /   1.1",host)
        self.setObjectName("cxrReview")
        self.setFeatures(W.QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.host = host
        self.pool = C.QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.pool.setThreadPriority(C.QThread.Priority.LowPriority)
        self.session = Session()
        self.pending = {}
        self.restore_sidebar = False
        self.narrow = None
        self.last = None
        for view in host.all_views:
            view.cxr_review = self
        body = W.QWidget()
        self.setWidget(body)
        self.setMinimumWidth(288)
        self.setMaximumWidth(408)
        layout = W.QVBoxLayout(body)
        layout.setContentsMargins(10,6,10,9)
        layout.setSpacing(6)
        top = W.QHBoxLayout()
        self.header = W.QLabel()
        self.header.setTextFormat(Qt.TextFormat.PlainText)
        self.about = W.QPushButton("Об ИИ")
        self.about.clicked.connect(lambda: information(self))
        top.addWidget(self.header,1)
        top.addWidget(self.about)
        layout.addLayout(top)
        self.preset = W.QComboBox()
        self.preset.addItem("Сбалансированный","balanced")
        self.preset.addItem("Высокая чувствительность","high_sensitivity")
        self.preset.activated.connect(self.start)
        layout.addWidget(self.preset)
        row = W.QHBoxLayout()
        self.run_button = W.QPushButton("Анализ окна")
        self.run_button.clicked.connect(self.start)
        self.multi = W.QPushButton("Все окна")
        self.multi.setToolTip("Обработать подходящие окна по очереди. Каждая пара CC и MLO считается один раз.")
        self.multi.clicked.connect(self.all_visible)
        row.addWidget(self.run_button,1)
        row.addWidget(self.multi)
        layout.addLayout(row)
        self.msg = label("")
        layout.addWidget(self.msg)
        layers = self.layer_grid = W.QGridLayout()
        layers.setVerticalSpacing(3)
        self.layers = []
        for i,name in enumerate(("Рамки","Контуры","КТИ","Маски","Подписи")):
            button = W.QCheckBox(name)
            button.setChecked(i!=3)
            button.toggled.connect(self.repaint_views)
            self.layers.append(button)
            layers.addWidget(button,i//3,i%3)
        layout.addLayout(layers)
        self.tabs = W.QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.report = W.QTextBrowser()
        self.report.setOpenLinks(False)
        self.report.anchorClicked.connect(self.filter)
        self.prob = W.QTextBrowser()
        self.scope = W.QTextBrowser()
        self.scope.setHtml(SCOPE)
        for page,title in ((self.report,"Обзор"),(self.prob,"Оценки"),(self.scope,"Границы")):
            page.setMinimumSize(0,0)
            self.tabs.addTab(page,title)
        layout.addWidget(self.tabs,1)
        self.save = W.QPushButton("Сохранить JSON")
        self.save.clicked.connect(self.export)
        layout.addWidget(self.save)
        layout.addWidget(label("ИИ может ошибаться. Нужна проверка врача."))
        self.visibilityChanged.connect(self.visibility)

    def adapt_width(self):
        narrow=self.host.width()<1060
        if self.narrow == narrow:
            return
        self.narrow=narrow
        if narrow and not self.host.sidebar.is_collapsed:
            self.restore_sidebar=True
            self.host.sidebar.set_collapsed(True)
        elif not narrow and self.restore_sidebar:
            self.restore_sidebar=False
            self.host.sidebar.set_collapsed(False)
        self.host.resizeDocks([self],[288 if narrow else 336],Qt.Orientation.Horizontal)

    def visibility(self,shown):
        if shown:
            self.narrow=None
            self.adapt_width()
            self.sync(True)
        elif self.restore_sidebar and not self.host._is_closing:
            self.restore_sidebar=False
            self.host.sidebar.set_collapsed(False)
        self.repaint_views()

    def repaint_views(self):
        for v in self.host.all_views:
            v.viewport().update()

    def inputs(self,i):
        if i in self.host._active_load_token_by_view:
            return (), "Дождитесь загрузки снимка."
        data = self.host.view_data[i]
        if data.modality == "MG":
            return mammo_review.pair(self.host, i)
        return (data,), unavailable(data)

    def reason(self,i):
        return self.inputs(i)[1]

    def result(self,i):
        members, why = self.inputs(i)
        if why or not members:
            return None
        report = members[0].cxr_result
        return report if all(d.cxr_result is report for d in members) else None

    def start(self,*_):
        self.submit(self.host.last_active_view_index)
        self.sync(True)

    def all_visible(self):
        for i,v in enumerate(self.host.all_views):
            if v.isVisible():
                self.submit(i)
        self.sync(True)

    def submit(self,i):
        members, why = self.inputs(i)
        if why or any(id(d) in self.pending for d in members):
            return
        job = Job(members,self.session,self.preset.currentData())
        job.signals.done.connect(self.complete,Qt.ConnectionType.QueuedConnection)
        for data in members:
            data.cxr_result = None
            data.cxr_section = -1
            data.cxr_message = ""
            self.pending[id(data)] = job
        self.pool.start(job)
        self.repaint_views()

    @C.pyqtSlot(object,object,str)
    def complete(self,job,result,error):
        for d, *_ in job.inputs:
            self.pending.pop(id(d),None)
        if self.host._is_closing:
            return
        ids = {id(d) for d, *_ in job.inputs}
        index = next((i for i, d in enumerate(self.host.view_data) if id(d) in ids), None)
        if index is not None:
            members, why = self.inputs(index)
            if (not why and {id(d) for d in members} == ids and
                    all(d.file_path == path and d.original_array is pixels and d.mammo_frame == frame
                        for d, pixels, path, frame in job.inputs)):
                for d in members:
                    d.cxr_result=result
                    d.cxr_message=error
        self.sync()
        self.repaint_views()

    def current(self,view):
        if not self.isVisible() or self.host._is_closing:
            return False
        i = self.host.get_view_index(view)
        d = view.measurement_data
        return i>=0 and d is self.host.view_data[i] and self.result(i) is not None

    def sync(self,force=False):
        if not self.isVisible() or self.host._is_closing:
            return
        i=self.host.last_active_view_index
        d=self.host.view_data[i]
        why=self.reason(i)
        busy=id(d) in self.pending
        result=self.result(i)
        # A partner may have been replaced even if the active image did not change.
        membership = tuple((id(x), j in self.host._active_load_token_by_view)
                           for j,x in enumerate(self.host.view_data))
        if membership != getattr(self, "_membership", ()):
            self._membership = membership
            self.repaint_views()
        key=(i,id(d),why,busy,id(result),d.cxr_message,d.cxr_section,len(self.pending),self.host.current_mode_index)
        if not force and key==self.last:
            return
        self.last=key
        mg = d.modality == "MG"
        self.setWindowTitle("ИИ · Маммография / WBF" if mg else "ИИ-анализ   ·   ОГК   /   1.1")
        for layer in self.layers[1:4]:
            layer.setVisible(not mg)
        if mg != getattr(self, "_mg_layout", False):
            self._mg_layout = mg
            self.layer_grid.addWidget(self.layers[4], 0 if mg else 1, 1)
        self.run_button.setText("Анализ пары" if mg else "Анализ окна")
        self.multi.setText("Все пары" if mg and all(x.modality == "MG" for x in self.host.view_data if x.is_loaded()) else "Все окна")
        name = d.mammo_frame.side + d.mammo_frame.view if mg and d.mammo_frame else d.view_position
        self.header.setText(f"Окно {i+1}"+("   ·   "+name if not why else ""))
        self.run_button.setEnabled(not busy and not why)
        self.multi.setVisible(len(self.host._get_current_views())>1)
        self.multi.setEnabled(any(not self.reason(j) and id(self.host.view_data[j]) not in self.pending
                                  for j,v in enumerate(self.host.all_views) if v.isVisible()))
        self.preset.setEnabled(not busy)
        self.save.setEnabled(bool(result))
        if not result:
            message=why or d.cxr_message or ("Локальный расчёт…  " + str(len(set(self.pending.values()))) + " в очереди" if busy else f"Выберите «{self.run_button.text()}».")
            self.msg.setText(("ИИ недоступен. " if why or d.cxr_message else "")+message)
            self.report.setHtml(SCOPE)
            self.prob.setPlainText("Нет оценок для этого окна.")
            return
        if mg:
            mammo_review.present(self, d, result)
            return
        from cadence_ai.aggregate import RU
        self.preset.setCurrentIndex(self.preset.findData(result["preset"]))
        self.msg.setText(f"Сигналов — {len(result['findings'])}   ·   {result['inference_ms']:.0f} мс")
        html=['<p><a href="all">Показать все зоны</a></p>']
        for j,part in enumerate(result["checklist"]):
            title=f"{j+1}. {part['title_ru']}"
            if part['status']=='attention':
                title="● "+title
            if j==d.cxr_section:
                title="▶ "+title
            html.append(f'<p><b><a href="s{j}">{title}</a></b><br>'+part['details_ru'])
            for finding in result["findings"]:
                if finding["id"] in part["finding_ids"]:
                    html.append("<br>"+finding["class_ru"]+" · "+finding["anatomical_zone_ru"])
                    for e in finding['evidence']:
                        kind="Совпадение рамки" if e["score_type"]=="matched_box" else "Метка снимка"
                        html.append(f"<br>{kind} {e['score_calibrated']:.1%}"+(" · мало примеров" if e['low_support'] else ""))
            html.append("</p>")
        bar=self.report.verticalScrollBar()
        offset=bar.value() if force else 0
        self.report.setHtml("".join(html))
        bar.setValue(offset)
        scores=["<p>Оценки вероятностей меток снимка. Не являются диагнозом. Прочерк означает отсутствие калибровки.</p>"]
        for k,p in result["image_scores"].items():
            value="—" if p is None else f"{p:.1%}"
            scores.append(f"<p>{RU[k]} <b>{value}</b></p>")
        self.prob.setHtml("".join(scores))

    def filter(self,url):
        d=self.host.view_data[self.host.last_active_view_index]
        if d.cxr_result and not d.mammo_frame:
            name=url.toString()
            d.cxr_section=int(name[1:]) if name.startswith('s') and name[1:].isdigit() else -1
            self.sync(True)
            self.repaint_views()

    def paint(self,painter,view):
        data=view.measurement_data
        d=data.cxr_result
        def pen(color,width):
            p=G.QPen(G.QColor(color))
            p.setCosmetic(True)
            p.setWidthF(width)
            painter.setPen(p)
        draw_boxes,contours,ctr,masks,labels=[s.isChecked() for s in self.layers]
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        if not data.mammo_frame and (contours or masks):
            for name,color in (("left_lung","#5de6ef"),("right_lung","#5de6ef"),("heart","#ff87b3")):
                shade=G.QColor(color)
                shade.setAlpha(40)
                painter.setBrush(G.QBrush(shade) if masks else Qt.BrushStyle.NoBrush)
                if contours:pen(color,1.5)
                else:painter.setPen(Qt.PenStyle.NoPen)
                for curve in d["anatomy_contours"][name]:
                    painter.drawPolygon(G.QPolygonF([C.QPointF(*p) for p in curve]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if not data.mammo_frame and ctr:
            pen("#fff1c8",1.6)
            for m in d["measurements"]:
                for line in m["lines"]:
                    painter.drawLine(C.QPointF(*line["p1"]),C.QPointF(*line["p2"]))
        if not draw_boxes:
            return
        selected=None if data.cxr_section<0 else d['checklist'][data.cxr_section]['finding_ids']
        pen("#ffc65b",2)
        captions=[]
        area=view.viewport().rect().adjusted(5,42,-5,-26)
        for f in d["findings"]:
            if data.mammo_frame and f["view"] != data.mammo_frame.view:continue
            if selected is not None and f["id"] not in selected:continue
            for ev in ([{"bbox_xyxy":f["box_xyxy"]}] if data.mammo_frame else f["evidence"]):
                if 'bbox_xyxy' not in ev:continue
                x,y,u,v=ev["bbox_xyxy"]
                box=C.QRectF(x,y,u-x,v-y)
                painter.drawRect(box)
                if labels:
                    rect=painter.worldTransform().mapRect(box).toRect().intersected(area)
                    if rect.width()>20 and rect.height()>16:
                        captions.append((rect,f["class_ru"]))
        painter.resetTransform()
        used=[]
        font=painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(G.QColor("#ffdc96"))
        for rect,caption in captions:
            fm=painter.fontMetrics()
            txt=fm.elidedText(caption,Qt.TextElideMode.ElideRight,min(190,area.width()-12))
            width=fm.horizontalAdvance(txt)+10
            x=min(rect.left(),area.right()-width)
            for y in (rect.top()-21,rect.top()+2,rect.bottom()-21):
                slot=C.QRect(x,y,width,20)
                if not area.contains(slot) or any(t.intersects(slot) for t in used):continue
                painter.fillRect(slot,G.QColor(14,22,32,220))
                painter.drawText(slot,Qt.AlignmentFlag.AlignCenter,txt)
                used.append(slot)
                break

    def export(self):
        i=self.host.last_active_view_index
        d=self.host.view_data[i]
        report=self.result(i)
        if not report or self.reason(i):return
        name = f"mammo_{report['side']}.json" if d.mammo_frame else "cxr.json"
        target,_=W.QFileDialog.getSaveFileName(self,"Новый файл результата",name,"JSON (*.json)")
        if not target or self.host.view_data[i] is not d or self.result(i) is not report:return
        try:
            with Path(target).with_suffix(".json").open("x",encoding="utf-8") as file:
                json.dump(report,file,indent=2,allow_nan=False,ensure_ascii=False)
        except (ValueError,OSError):
            self.msg.setText("Укажите новый доступный путь для JSON.")
