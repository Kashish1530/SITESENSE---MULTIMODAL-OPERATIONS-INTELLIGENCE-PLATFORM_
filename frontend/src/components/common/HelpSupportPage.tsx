import { BookOpen, Bot, LifeBuoy, Mail, Phone, ShieldCheck } from 'lucide-react'
import type { DemoUser } from '../../data/users'

type Props = {
    currentUser: DemoUser
    onNavigate: (page: string) => void
}

export default function HelpSupportPage({ currentUser, onNavigate }: Props) {
    return (
        <div className="space-y-6">
            <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">
                    Field Supervisor Support
                </p>
                <h1 className="mt-1 text-2xl font-bold text-slate-900">
                    Help &amp; Support
                </h1>
                <p className="mt-1 text-sm text-slate-500">
                    Get instant guidance from the SiteSense AI Operations Agent, review safety guidelines, or reach site operations support.
                </p>
            </div>

            <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
                <div className="rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50 to-white p-5 shadow-xs">
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-600 text-white">
                        <Bot size={20} />
                    </div>
                    <h2 className="mt-4 text-base font-bold text-slate-900">
                        AI Operations Chatbot
                    </h2>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">
                        Ask questions about PPE rules, hazard reporting, or upload site photos for instant AI inspection analysis.
                    </p>
                    <button
                        type="button"
                        onClick={() => onNavigate('Intelligence Chat')}
                        className="mt-4 inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                        Open Intelligence Chat
                    </button>
                </div>

                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
                        <BookOpen size={20} />
                    </div>
                    <h2 className="mt-4 text-base font-bold text-slate-900">
                        Safety Guidelines
                    </h2>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">
                        Browse official handbooks, warehouse safety clauses, and compliance SOPs indexed for your site.
                    </p>
                    <button
                        type="button"
                        onClick={() => onNavigate('Policies & Knowledge')}
                        className="mt-4 inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                        View Guidelines
                    </button>
                </div>

                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
                        <LifeBuoy size={20} />
                    </div>
                    <h2 className="mt-4 text-base font-bold text-slate-900">
                        Operations Desk
                    </h2>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">
                        Signed in as <strong>{currentUser.name}</strong> ({currentUser.employeeId}). Reach your site supervisor or IT desk below.
                    </p>
                    <div className="mt-4 space-y-1.5 text-xs text-slate-600">
                        <p className="flex items-center gap-2">
                            <Mail size={13} className="text-slate-400" />
                            support@sitesense.io
                        </p>
                        <p className="flex items-center gap-2">
                            <Phone size={13} className="text-slate-400" />
                            +1 (800) 555-0194
                        </p>
                        <p className="flex items-center gap-2 text-emerald-700 font-medium">
                            <ShieldCheck size={13} />
                            24/7 Safety Escalation Active
                        </p>
                    </div>
                </div>
            </div>
        </div>
    )
}
