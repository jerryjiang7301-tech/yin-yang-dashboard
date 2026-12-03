/* Offline KLineChart: shared time scale, price pane and volume pane. */
"use strict";
(() => {
  const en = new URLSearchParams(location.search).get("lang") === "en";
  if (en) {
    document.documentElement.lang = "en";
    document.querySelectorAll(".chart-section h2").forEach((h,i) => h.textContent = ["Intraday", "Daily candles"][i]);
  }
  const names = {"时间":"Time","日期":"Date","开":"O","高":"H","低":"L","收":"C","涨幅":"Change","成交量":"Vol"};
  const tr = s => en ? s.replace(/时间|日期|成交量|涨幅|开|高|低|收/g, k => names[k]) : s;
  window.addEventListener("error", event => console.error(event.error?.stack || event.message));
  function makeRenderer(chartId, infoId) {
  const chartElement = document.getElementById(chartId), infoElement = document.getElementById(infoId);
  const volName = chartId === "chart" ? "MATRIX_VOL" : `MATRIX_${chartId}_VOL`;
  const vol250Name = `${volName}250`;
  const red = "#d34553", green = "#188572", grey = "#8b969b";
  const family = "Segoe UI, Microsoft YaHei UI, PingFang SC, Arial, sans-serif";
  const dayFormat = new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"});
  const minuteFormat = new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hour12:false});
  let activeMode = "daily";
  let latestMinute = null;
  let referenceClose = null, percentTicks = [];
  const percent = value => {
    if (!(referenceClose > 0) || !Number.isFinite(value)) return null;
    const change = (value / referenceClose - 1) * 100;
    return `${change > 0 ? "+" : ""}${change.toFixed(2)}%`;
  };
  klinecharts.registerYAxis({name:`matrix_price_${chartId}`,createTicks:({defaultTicks}) => {
    percentTicks = [];
    if (activeMode !== "minute" || !(referenceClose > 0)) return defaultTicks;
    return defaultTicks.map(tick => {
      const change = percent(Number(tick.value));
      percentTicks.push(change);
      return {...tick,text:chartElement.clientWidth >= 440 ? `${tick.text}  ${change}` : change};
    });
  }});
  const fixedTicks = [[0,"09:30"],[60,"10:30"],[120.5,"11:30 / 13:00"],[181,"14:00"],[241,"15:00"]];
  klinecharts.registerXAxis({name:`matrix_session_${chartId}`,createTicks:({bounding,defaultTicks}) => {
    if (activeMode !== "minute") return defaultTicks;
    return fixedTicks.map(([index,text]) => ({value:index,text,
      coord:Math.max(23,Math.min(bounding.width-23,(index+1.5)*bounding.width/244))}));
  }});
  function minuteInfo(row) {
    const box = infoElement;
    box.replaceChildren();
    if (!row || !Number.isFinite(row.close)) return;
    for (const [label,value] of [["时间",minuteFormat.format(row.timestamp)],["开",row.open.toFixed(2)],
      ["高",row.high.toFixed(2)],["低",row.low.toFixed(2)],["收",row.close.toFixed(2)]]) {
      const span = document.createElement("span");
      span.textContent = `${tr(label)}: ${value}`;
      if (label === "收") span.style.color = row.close > row.open ? red : row.close < row.open ? green : grey;
      box.append(span);
    }
    const change = percent(row.close);
    if (change !== null) {
      const span = document.createElement("span");
      span.textContent = `${tr("涨幅")}: ${change}`;
      span.title = en ? "Change from the previous close" : "相对此前一交易日收盘价（所选日期前复权口径）";
      span.style.color = row.close > referenceClose ? red : row.close < referenceClose ? green : grey;
      box.append(span);
    }
  }
  function sessionRows(state) {
    if (!state.rows.length || !state.session) return [];
    const actual = new Map(state.rows.map(row => [row.timestamp,row]));
    const output = [];
    for (const [start,length] of [["09:30",121],["13:00",121]]) {
      const base = Date.parse(`${state.session}T${start}:00+08:00`);
      for (let i=0;i<length;i++) {
        const timestamp = base+i*60000;
        output.push(actual.get(timestamp) || {timestamp});
      }
    }
    return output;
  }
  const line = (color,size=1.2) => ({color,size,style:"solid",smooth:false,dashedValue:[2,2]});
  const barStyles = ({current}) => {
    const row = current.kLineData || {};
    const color = row.close > row.open ? red : row.close < row.open ? green : grey;
    return {color, borderColor:color};
  };
  klinecharts.registerIndicator({
    name:volName, shortName:"VOL", series:"volume", precision:0,
    minValue:0, shouldFormatBigNumber:true, calcParams:[],
    figures:[{key:"volume", title:tr("成交量: "), type:"bar", baseValue:0, styles:barStyles}],
    calc: rows => rows.map(row => ({volume:row.volume})),
    createTooltipDataSource:({crosshair}) => {
      const row = crosshair.paneId ? crosshair.kLineData : latestMinute;
      const value = Number.isFinite(row?.volume) ? klinecharts.utils.formatBigNumber(row.volume) : "--";
      return {name:"",calcParamsText:"",icons:[],values:[{title:tr("成交量: "),value}]};
    }
  });
  klinecharts.registerIndicator({
    name:vol250Name, shortName:"VOL", series:"volume", precision:0,
    minValue:0, shouldFormatBigNumber:true, calcParams:[],
    figures:[{key:"volume", title:tr("成交量: "), type:"bar", baseValue:0, styles:barStyles},
      {key:"vma", title:"MA250: ", type:"line"}],
    styles:{lines:[line("#9c7b33",1.3)]},
    calc: rows => rows.map(row => ({volume:row.volume, vma:row.volumeAverage250}))
  });
  const chart = klinecharts.init(chartElement, {locale:en ? "en-US" : "zh-CN", timezone:"Asia/Shanghai",
    layout:[{type:"candle",options:{axisOptions:{name:`matrix_price_${chartId}`}}},{type:"xAxis",options:{axisOptions:{name:`matrix_session_${chartId}`,scrollZoomEnabled:false}}}],styles:{
    grid:{horizontal:{color:"#edf0f2",dashedValue:[2,4]}, vertical:{show:false}},
    candle:{type:"candle_solid", bar:{upColor:red,downColor:green,noChangeColor:grey,
      upBorderColor:red,downBorderColor:green,noChangeBorderColor:grey,
      upWickColor:red,downWickColor:green,noChangeWickColor:grey},
      area:{lineColor:"#326d9c",lineSize:1.5,backgroundColor:"transparent",point:{show:false}},
      tooltip:{text:{size:chartId === "chart" ? 13 : 11,color:"#53636b",family},showType:"standard",
        custom:({current:row}) => !row || !Number.isFinite(row.close) ? [] : [
          {title:tr(activeMode === "daily" ? "日期: " : "时间: "),value:(activeMode === "daily" ? dayFormat : minuteFormat).format(row.timestamp)},
          {title:tr("开: "),value:row.open.toFixed(2)}, {title:tr("高: "),value:row.high.toFixed(2)},
          {title:tr("低: "),value:row.low.toFixed(2)},
          {title:tr("收: "),value:{text:row.close.toFixed(2),color:row.close > row.open ? red : row.close < row.open ? green : grey}}
        ]},
      priceMark:{high:{show:false},low:{show:false},last:{upColor:red,downColor:green,noChangeColor:grey}}},
    indicator:{lines:[line("#be7146"),line("#3d80ad"),line("#b04e7c"),line("#53885f"),line("#8574ad",1.3)],
      tooltip:{showName:false,showParams:false,text:{size:chartId === "chart" ? 13 : 11,color:"#53636b",family}}},
    xAxis:{tickText:{color:"#687980",size:12,family},axisLine:{color:"#e1e6e9"}},
    yAxis:{tickText:{color:"#687980",size:12,family},axisLine:{color:"#e1e6e9"}},
    separator:{color:"#dfe5e8",size:1,fill:true},
    crosshair:{horizontal:{line:{color:"#81949d"},text:{size:12,family}},vertical:{line:{color:"#81949d"},text:{size:12,family}}}
  }});
  chart.setPriceVolumePrecision(2,0);
  let current = null, applied = 0, volumePane = null, crosshairCount = 0;
  chart.subscribeAction("onCrosshairChange", value => {
    crosshairCount++;
    if (activeMode === "minute") minuteInfo(value.kLineData);
  });
  chartElement.addEventListener("mouseleave", () => {
    if (activeMode === "minute") minuteInfo(latestMinute);
  });
  function fitSession() {
    const width = chart.getSize("candle_pane","main")?.width;
    if (!width) return;
    // KLineChart rejects spacing below one pixel; keep the full session visible on narrow panes.
    chart.setBarSpace(Math.max(1,width/244));
    chart.setOffsetRightDistance(width/244);
    chart.scrollToRealTime();
  }
  function panes(mode) {
    activeMode = mode;
    infoElement.style.display = mode === "minute" ? "block" : "none";
    chart.setZoomEnabled(mode === "daily");
    chart.setScrollEnabled(mode === "daily");
    chart.removeIndicator("candle_pane");
    if (volumePane) chart.removeIndicator(volumePane);
    if (mode === "daily") chart.createIndicator({name:"MA",calcParams:[5,10,20,60,250]}, false, {id:"candle_pane"});
    chart.setStyles({candle:{type:mode === "daily" ? "candle_solid" : "area",
      tooltip:{showRule:mode === "daily" ? "always" : "none"},priceMark:{show:mode === "daily"}}});
    volumePane = chart.createIndicator(mode === "daily" ? vol250Name : volName, false,
      {id:"volume_pane", height:Math.max(chartId === "chart" ? 110 : 65,Math.round(chartElement.clientHeight * .25)),
        minHeight:chartId === "chart" ? 90 : 55,dragEnabled:true});
  }
  function receive(state, bridge) {
    referenceClose = Number.isFinite(state.referenceClose) && state.referenceClose > 0 ? state.referenceClose : null;
    latestMinute = state.mode === "minute" ? state.rows.at(-1) : null;
    chartElement.style.visibility = state.rows.length ? "visible" : "hidden";
    if (state.mode === "minute") {
      if (!current || current.mode !== state.mode) panes(state.mode);
      chart.applyNewData(sessionRows(state),false,() => {
        fitSession();
        minuteInfo(latestMinute);
        if (current?.revision === state.revision) {
          applied=state.revision;
          bridge.appliedRevision(applied);
        }
      });
      current=state;
      return;
    }
    const reset = !current || state.key !== current.key || state.mode !== current.mode || !current.rows.length;
    if (reset) {
      panes(state.mode);
      chart.applyNewData(state.rows, false, () => {
        const width = chart.getSize("candle_pane")?.width || chartElement.clientWidth - 70;
        chart.setBarSpace(Math.max(3,Math.min(24,width / (state.mode === "daily" ? Math.min(80,Math.max(12,state.rows.length+4)) : Math.max(30,state.rows.length)))));
        chart.setOffsetRightDistance(12);
        chart.scrollToRealTime();
        applied = state.revision;
        bridge.appliedRevision(applied);
      });
    } else {
      // Preserve the user's zoom and scroll position when only the latest bars change.
      const prefix = current.rows.slice(0,-1);
      const compatible = state.rows.length >= current.rows.length && prefix.every((row,i) => JSON.stringify(row) === JSON.stringify(state.rows[i]));
      if (compatible) {
        const updates = state.rows.slice(Math.max(0,current.rows.length - 1));
        updates.forEach(row => chart.updateData(row));
      } else chart.applyNewData(state.rows, false);
      applied = state.revision;
      bridge.appliedRevision(applied);
    }
    current = state;
  }
  new ResizeObserver(() => { chart.resize(); if (activeMode === "minute") fitSession(); }).observe(chartElement);
  // Native checks verify data, indicators and interaction, not screenshots alone.
  return {chart, receive, stats:() => ({mode:current?.mode, bars:current?.rows.length || 0,
    timelineSlots:chart.getDataList().length, fixedTimeline:activeMode === "minute",
    timelineLabels:activeMode === "minute" ? fixedTicks.map(t=>t[1]) : [],
    referenceClose, percentTicks, latestChange:latestMinute ? percent(latestMinute.close) : null,
    filledSlots:chart.getDataList().map((row,index)=>Number.isFinite(row.close)?index:null).filter(index=>index!==null),
    revision:applied, range:chart.getVisibleRange(),crosshairCount,
    ma:chart.getIndicatorByPaneId("candle_pane","MA")?.calcParams || [],
    volume:chart.getIndicatorByPaneId(volumePane,current?.mode === "daily" ? vol250Name : volName), size:chart.getSize(),
    priceSize:chart.getSize("candle_pane"),volumeSize:chart.getSize(volumePane)})};
  }
  let single=null, minute=null, daily=null, stacked=false;
  window.matrixChart = {get chart(){return single?.chart;},get minute(){return minute;},get daily(){return daily;},
    stats:() => stacked ? {mode:"stacked",minute:minute.stats(),daily:daily.stats()} : single?.stats()};
  new QWebChannel(qt.webChannelTransport, channel => {
    const bridge = channel.objects.stockChart;
    bridge.stateChanged.connect(value => {
      const state=JSON.parse(value);
      stacked=state.mode === "stacked";
      document.getElementById("plot").hidden=stacked;
      document.getElementById("stacked").hidden=!stacked;
      if(stacked){
        minute ||= makeRenderer("minute-chart","stack-minute-info");
        daily ||= makeRenderer("daily-chart","daily-info");
        let completed=0;
        const done={appliedRevision:revision=>{if(++completed===2)bridge.appliedRevision(revision);}};
        minute.receive({...state,mode:"minute",rows:state.minute},done);
        daily.receive({...state,mode:"daily",rows:state.daily},done);
      }else{
        single ||= makeRenderer("chart","minute-info");
        single.receive(state,bridge);
      }
    });
    bridge.ready();
  });
})();
