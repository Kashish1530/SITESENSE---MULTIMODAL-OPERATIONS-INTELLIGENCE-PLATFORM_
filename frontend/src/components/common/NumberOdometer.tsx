import { useEffect, useState } from 'react'

const DIGITS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]

function OdometerDigit({ digit }: { digit: number }) {
    const [displayDigit, setDisplayDigit] = useState(0)

    useEffect(() => {
        setDisplayDigit(digit)
    }, [digit])

    return (
        <span className="relative inline-block h-[1em] w-[0.62em] overflow-hidden tabular-nums">
            <span
                className="flex flex-col transition-transform duration-700 ease-out motion-reduce:transition-none"
                style={{ transform: `translateY(-${displayDigit}em)` }}
            >
                {DIGITS.map((d) => (
                    <span key={d} data-digit={d} className="odometer-digit block h-[1em] leading-[1em]" />
                ))}
            </span>
        </span>
    )
}

type NumberOdometerProps = {
    value: number | string
    className?: string
}

/**
 * Live number display with rolling-odometer digits: each digit spins to
 * its new value (and rolls up from 0 on mount) whenever the value changes,
 * e.g. when dashboard metrics refresh. Non-digit characters (%, commas,
 * decimals) render statically. The full value is exposed to assistive
 * tech and text queries via a visually hidden copy; the rolling columns
 * are aria-hidden and carry no text nodes (glyphs come from the
 * `.odometer-digit` CSS rule using `attr(data-digit)`).
 */
export default function NumberOdometer({ value, className = '' }: NumberOdometerProps) {
    const text = String(value)
    const chars = [...text]

    return (
        <span className={`inline-block ${className}`}>
            <span className="sr-only">{text}</span>
            <span aria-hidden="true">
                {chars.map((char, index) => {
                    const key = `${chars.length - index}`
                    return /^\d$/.test(char) ? (
                        <OdometerDigit key={key} digit={Number(char)} />
                    ) : (
                        <span key={key}>{char}</span>
                    )
                })}
            </span>
        </span>
    )
}
