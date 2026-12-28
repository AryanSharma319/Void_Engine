import {create} from 'zustand';
type State={toast:string|null;notify:(s:string)=>void;clear:()=>void;collapsed:boolean;toggle:()=>void};
export const useUI=create<State>((set)=>({toast:null,notify:(toast)=>{set({toast});setTimeout(()=>set({toast:null}),3500)},clear:()=>set({toast:null}),collapsed:false,toggle:()=>set(s=>({collapsed:!s.collapsed}))}));
