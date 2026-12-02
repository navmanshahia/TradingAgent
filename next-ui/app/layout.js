import './globals.css';
import {Shell} from './shell';
export const metadata={title:'QUANT NEXUS',description:'Local quantitative research and paper execution workbench'};
export default function Layout({children}){return <html lang="en"><body><Shell>{children}</Shell></body></html>}
