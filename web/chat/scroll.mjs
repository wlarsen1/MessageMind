// The message viewport scrolls independently of the always-visible composer.
export function createChatScroll(viewport){
 const updateAppHeight=()=>document.documentElement.style.setProperty('--app-height',(window.visualViewport?.height||window.innerHeight)+'px');
 window.visualViewport?.addEventListener('resize',updateAppHeight);
 updateAppHeight();
 const updateHeight=()=>viewport.style.setProperty('--viewport-height',viewport.clientHeight+'px');
 const observer=new ResizeObserver(updateHeight);observer.observe(viewport);
 return {
  refresh:updateHeight,
  toTurn(element){
   requestAnimationFrame(()=>{
    updateHeight();
    const top=viewport.scrollTop+element.getBoundingClientRect().top-viewport.getBoundingClientRect().top-20;
    viewport.scrollTo({top:Math.max(0,top),behavior:'instant'});
   });
  },
  reset(){viewport.scrollTop=0;},
 };
}
