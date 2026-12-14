/* Small helpers shared by all pages */
(function(){
  // auto-hide toasts
  setTimeout(()=>document.querySelectorAll('.toast').forEach(t=>{t.style.transition='.4s';t.style.opacity=0;setTimeout(()=>t.remove(),400)}),5200);
  // close menus on outside click
  document.addEventListener('click',e=>{document.querySelectorAll('.menu.open').forEach(m=>{if(!m.parentElement.contains(e.target))m.classList.remove('open')})});
  // keyboard shortcuts: Alt+I income, Alt+E expense, Alt+J journal
  document.addEventListener('keydown',e=>{
    if(!e.altKey)return;
    const map={i:'/income/new/',e:'/expense/new/',j:'/journal/new/',t:'/transfer/new/',d:'/',r:'/reports/'};
    const k=e.key.toLowerCase(); if(map[k]){e.preventDefault();location.href=map[k];}
  });
})();
function fmtBDT(n,dec=2){
  n=Number(n||0);const neg=n<0;n=Math.abs(n);
  let [w,f]=n.toFixed(dec).split('.');
  if(w.length>3){let h=w.slice(0,-3),t=w.slice(-3);h=h.replace(/\B(?=(\d{2})+(?!\d))/g,',');w=h+','+t;}
  const s=w+(dec?'.'+f:'');return neg?'('+s+')':s;
}
function shortBDT(n){n=Number(n||0);const a=Math.abs(n);
  if(a>=1e7)return (n/1e7).toFixed(2)+' Cr';if(a>=1e5)return (n/1e5).toFixed(2)+' L';if(a>=1e3)return (n/1e3).toFixed(0)+'K';return n.toFixed(0);}
function quickPeriod(sel){
  const f=sel.form, v=sel.value, d=new Date(); if(!v)return;
  const iso=x=>new Date(x.getTime()-x.getTimezoneOffset()*6e4).toISOString().slice(0,10);
  let a,b;
  if(v.includes('|')){[a,b]=v.split('|');}
  else if(v==='month'){a=iso(new Date(d.getFullYear(),d.getMonth(),1));b=iso(d);}
  else if(v==='lastmonth'){a=iso(new Date(d.getFullYear(),d.getMonth()-1,1));b=iso(new Date(d.getFullYear(),d.getMonth(),0));}
  else if(v==='quarter'){const q=Math.floor(d.getMonth()/3)*3;a=iso(new Date(d.getFullYear(),q,1));b=iso(d);}
  f.from.value=a;f.to.value=b;f.submit();
}
/* Chart.js defaults for the warm theme */
window.PALETTE=['#C2683F','#5E8C6A','#4F7CA3','#C98E22','#B05A6F','#7D5A86','#8C7B6B','#D9A07E','#93B59B','#88A9C6'];
function chartDefaults(){
  if(!window.Chart)return;
  Chart.defaults.font.family='"Plus Jakarta Sans",system-ui,sans-serif';
  Chart.defaults.font.size=12;Chart.defaults.color='#8C7C6F';
  Chart.defaults.plugins.legend.labels.usePointStyle=true;Chart.defaults.plugins.legend.labels.boxWidth=8;
  Chart.defaults.plugins.tooltip.backgroundColor='#3A2E27';Chart.defaults.plugins.tooltip.padding=10;
  Chart.defaults.plugins.tooltip.cornerRadius=10;Chart.defaults.plugins.tooltip.titleFont={weight:'700'};
  Chart.defaults.plugins.tooltip.callbacks.label=c=>' '+(c.dataset.label?c.dataset.label+': ':'')+'৳ '+fmtBDT(c.parsed.y!==undefined&&c.chart.config.type!=='doughnut'?(c.chart.options.indexAxis==='y'?c.parsed.x:c.parsed.y):c.parsed,0);
  Chart.defaults.scale.grid.color='#F0E6DB';Chart.defaults.scale.border={display:false};
}
