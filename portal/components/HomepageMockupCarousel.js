'use client';

import { useState, useEffect, useCallback } from 'react';
import Image from 'next/image';
import { usePathname } from 'next/navigation';
import { ChevronLeft, ChevronRight } from 'lucide-react';

const homepageImages = [
  {
    src: '/screenshots/hero-en-1-watermark.png',
    srcZh: '/screenshots/hero-zh-1-watermark.png',
    alt: "Dynamic watermarking: embed each viewer's email, IP, and timestamp on viewed pages and PDF downloads",
    altZh: '后台直写动态水印：在线预览与下载 PDF 均带访客邮箱、IP 与访问时间',
    url: 'https://app.coneshare.com/view/PpyMwCrvJeQAXlaq1cREAw',
    urlZh: 'https://app.coneshare.com/view/RdZtKdVC9e_k8S1UXnRFtQ',
  },
  {
    src: '/screenshots/hero-en-2-dataroom.png',
    srcZh: '/screenshots/hero-zh-2-dataroom.png',
    alt: 'Structured virtual data rooms: control folder visibility and download permissions per external link',
    altZh: '结构化虚拟数据室：按合作方链接独立分配目录可见与下载权限',
    url: 'https://app.coneshare.com/datarooms',
  },
  {
    src: '/screenshots/hero-en-3-share-link.png',
    srcZh: '/screenshots/hero-zh-3-share-link.png',
    alt: 'Controlled share links: configure email allowlists, passwords, NDA acceptance, and download limits',
    altZh: '受控外发链接：独立配置邮箱白名单、保密协议（NDA）、水印与下载开关',
    url: 'https://app.coneshare.com/datarooms/links',
  },
  {
    src: '/screenshots/hero-en-4-analytics.png',
    srcZh: '/screenshots/hero-zh-4-analytics.png',
    alt: 'Page-by-page reading analytics: track viewing duration per slide and detect forwarded links',
    altZh: '逐页阅读追踪：实时记录每页停留秒数与链接转发轨迹',
    url: 'https://app.coneshare.com/analytics/sessions',
  },
];

export function HomepageMockupCarousel({ autoPlayInterval = 6000, locale }) {
  const pathname = usePathname();
  const isZh = locale === 'zh' || pathname?.startsWith('/zh');
  const [currentIndex, setCurrentIndex] = useState(0);

  const goToPrevious = () => {
    const isFirstSlide = currentIndex === 0;
    const newIndex = isFirstSlide ? homepageImages.length - 1 : currentIndex - 1;
    setCurrentIndex(newIndex);
  };

  const goToNext = useCallback(() => {
    const isLastSlide = currentIndex === homepageImages.length - 1;
    const newIndex = isLastSlide ? 0 : currentIndex + 1;
    setCurrentIndex(newIndex);
  }, [currentIndex]);

  const goToSlide = (slideIndex) => {
    setCurrentIndex(slideIndex);
  };

  useEffect(() => {
    if (!autoPlayInterval) return;
    const interval = setInterval(() => {
      goToNext();
    }, autoPlayInterval);
    return () => clearInterval(interval);
  }, [currentIndex, autoPlayInterval, goToNext]);

  return (
    <div className="relative w-full">
      {/* Outer Browser Mock Frame */}
      <div className="relative rounded-2xl border border-gray-200 bg-gray-900/5 p-2 shadow-2xl backdrop-blur-sm">
        <div className="rounded-xl border border-gray-200/80 bg-white shadow-sm overflow-hidden relative">
          
          {/* Browser Bar */}
          <div className="bg-gray-50 border-b border-gray-150 px-4 py-3 flex items-center gap-2">
            <span className="h-3 w-3 rounded-full bg-red-400"></span>
            <span className="h-3 w-3 rounded-full bg-yellow-400"></span>
            <span className="h-3 w-3 rounded-full bg-green-400"></span>
            <div className="bg-white border border-gray-200 rounded text-[10px] text-gray-400 px-6 py-0.5 ml-4 flex-grow max-w-md truncate select-none">
              {isZh && homepageImages[currentIndex].urlZh
                ? homepageImages[currentIndex].urlZh
                : homepageImages[currentIndex].url}
            </div>
          </div>

          {/* Slides Viewport */}
          <div className="overflow-hidden relative bg-gray-50">
            <div
              className="flex transition-transform ease-in-out duration-500"
              style={{ transform: `translateX(-${currentIndex * 100}%)` }}
            >
              {homepageImages.map((image, index) => (
                <div key={index} className="w-full flex-shrink-0 relative">
                  <Image
                    src={isZh ? image.srcZh : image.src}
                    alt={isZh ? image.altZh : image.alt}
                    width={1200}
                    height={750}
                    className="w-full h-auto object-contain"
                    priority={index === 0}
                  />
                </div>
              ))}
            </div>

            {/* Left/Right Control Buttons */}
            <button
              onClick={goToPrevious}
              className="absolute top-1/2 left-3 -translate-y-1/2 bg-black/20 hover:bg-black/40 text-white p-1.5 rounded-full shadow transition-all focus:outline-none"
              aria-label="Previous slide"
            >
              <ChevronLeft className="h-5 w-5" />
            </button>
            <button
              onClick={goToNext}
              className="absolute top-1/2 right-3 -translate-y-1/2 bg-black/20 hover:bg-black/40 text-white p-1.5 rounded-full shadow transition-all focus:outline-none"
              aria-label="Next slide"
            >
              <ChevronRight className="h-5 w-5" />
            </button>

            {/* Slider Dots */}
            <div className="absolute bottom-4 left-1/2 -translate-x-1/2 flex space-x-1.5 z-10 bg-black/10 rounded-full px-3 py-1.5 backdrop-blur-xs">
              {homepageImages.map((_, index) => (
                <button
                  key={index}
                  onClick={() => goToSlide(index)}
                  className={`h-2 w-2 rounded-full transition-all duration-300 ${
                    currentIndex === index ? 'bg-white scale-125' : 'bg-white/40 hover:bg-white/70'
                  }`}
                  aria-label={`Go to slide ${index + 1}`}
                />
              ))}
            </div>

          </div>

        </div>
      </div>
      
      {/* Caption/Label below the browser */}
      <p className="mt-3 text-center text-xs text-gray-500 italic select-none">
        {isZh ? homepageImages[currentIndex].altZh : homepageImages[currentIndex].alt}
      </p>
    </div>
  );
}
